#!/usr/bin/env python3
"""Local browser GUI for roblox-qa. No Electron, no cloud, no AI.

Starts a tiny web server on 127.0.0.1 and opens the default browser.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import cli as CLI
import tools as TOOLS

GUI_DIR = os.path.join(HERE, "gui")
RUNS_INDEX = os.path.join(HERE, "runs")
UPLOADS = os.path.join(HERE, "runs", "_uploads")

_jobs = {}
_jobs_lock = threading.Lock()


def _json_bytes(obj, code=200):
    raw = json.dumps(obj, indent=2, default=str).encode("utf-8")
    return code, "application/json; charset=utf-8", raw


def _safe_under(root, rel):
    root = os.path.abspath(root)
    full = os.path.abspath(os.path.join(root, rel))
    if full == root or full.startswith(root + os.sep):
        return full
    return None


def list_runs(limit=30):
    found = []
    roots = [RUNS_INDEX]
    # Also pick up qa-runs folders next to the sample and cwd.
    for extra in (
        os.path.join(HERE, "sample", "qa-runs"),
        os.path.join(os.getcwd(), "qa-runs"),
    ):
        if extra not in roots:
            roots.append(extra)
    seen = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if "qa_report.json" in filenames:
                report = os.path.join(dirpath, "qa_report.json")
                if report in seen:
                    continue
                seen.add(report)
                try:
                    data = json.load(open(report, encoding="utf-8"))
                except Exception:
                    data = {}
                found.append(dict(
                    id=os.path.relpath(dirpath, HERE).replace(os.sep, "/"),
                    path=dirpath,
                    verdict=data.get("verdict"),
                    mode=data.get("mode"),
                    build=data.get("build"),
                    runtime_s=data.get("runtime_s"),
                    generated_at=data.get("generated_at"),
                    blockers=len(data.get("blockers") or []),
                    warnings=len(data.get("warnings") or []),
                    mtime=os.path.getmtime(report),
                ))
            # don't descend into work copies
            dirnames[:] = [d for d in dirnames if d not in ("work", "snapshot", "harness", ".git")]
    found.sort(key=lambda r: r.get("mtime") or 0, reverse=True)
    return found[:limit]


def _artifact_urls(out_dir, report):
    arts = report.get("artifacts") or {}
    def rel(p):
        if not p:
            return None
        p = os.path.abspath(p)
        if not os.path.exists(p):
            return None
        try:
            r = os.path.relpath(p, out_dir).replace(os.sep, "/")
        except ValueError:
            return None
        return "/files/" + os.path.relpath(out_dir, HERE).replace(os.sep, "/") + "/" + r

    hud = {}
    hud_dir = os.path.join(out_dir, "hud")
    for name, key in (
        ("hud_390x844.png", "phone_portrait"),
        ("hud_844x390.png", "phone_landscape"),
        ("hud_1920x1080.png", "desktop"),
        ("hud_overview.png", "overview"),
    ):
        p = os.path.join(hud_dir, name)
        if os.path.isfile(p):
            hud[key] = rel(p)
    still = arts.get("best_still") or os.path.join(out_dir, "stills", "BEST_squad_playtest.jpg")
    clips = arts.get("clips") or []
    video = None
    for c in clips:
        if str(c).endswith(".mp4") and os.path.isfile(c):
            video = rel(c)
            break
    if not video:
        mp4 = os.path.join(out_dir, "videos", "squad_playtest.mp4")
        if os.path.isfile(mp4):
            video = rel(mp4)
    return dict(
        report_md=rel(os.path.join(out_dir, "REPORT.md")),
        report_json=rel(os.path.join(out_dir, "qa_report.json")),
        gate=rel(os.path.join(out_dir, "prepublish_gate.txt")),
        hud=hud,
        squad_still=rel(still) if still and os.path.isfile(still) else None,
        squad_video=video,
        replay=rel(os.path.join(out_dir, "replay.json")) if os.path.isfile(os.path.join(out_dir, "replay.json")) else None,
        replay_viewer="/replay-viewer.html",
    )


def run_job(job_id, target, mode, out_dir):
    job = _jobs[job_id]
    log_path = os.path.join(out_dir, "gui_run.log")
    os.makedirs(out_dir, exist_ok=True)
    job["status"] = "running"
    job["out"] = out_dir
    try:
        # Run in-process via cli so we share the same interpreter / venv.
        # Capture by redirecting at the OS level through a subprocess so the GUI stays responsive.
        import subprocess
        py = TOOLS.python_exe()
        cmd = [py, os.path.join(HERE, "cli.py"), "check", target, "--mode", mode, "--out", out_dir]
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PATH"] = os.path.join(HERE, ".tools", "bin") + os.pathsep + env.get("PATH", "")
        proc = subprocess.Popen(
            cmd, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", env=env,
        )
        job["pid"] = proc.pid
        with open(log_path, "w", encoding="utf-8") as log:
            for line in proc.stdout:
                log.write(line)
                log.flush()
                job["log"] = (job.get("log") or "") + line
                if len(job["log"]) > 200000:
                    job["log"] = job["log"][-150000:]
        rc = proc.wait()
        job["exit_code"] = rc
        report_path = os.path.join(out_dir, "qa_report.json")
        if os.path.isfile(report_path):
            report = json.load(open(report_path, encoding="utf-8"))
            job["report"] = report
            job["verdict"] = report.get("verdict")
            job["artifacts"] = _artifact_urls(out_dir, report)
            job["status"] = "done"
        else:
            job["status"] = "error"
            job["error"] = "QA finished without qa_report.json (exit %s). See the log." % rc
    except Exception as e:
        job["status"] = "error"
        job["error"] = "%s\n%s" % (e, traceback.format_exc())
        job["log"] = (job.get("log") or "") + "\n" + job["error"]


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[gui] " + (fmt % args) + "\n")

    def _send(self, code, ctype, body, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path in ("/", "/index.html"):
            return self._file(os.path.join(GUI_DIR, "index.html"), "text/html; charset=utf-8")
        if path == "/replay-viewer.html":
            return self._file(os.path.join(HERE, "replay-viewer.html"), "text/html; charset=utf-8")
        if path == "/api/health":
            luau = TOOLS.find_luau()
            return self._send(*_json_bytes(dict(
                ok=True,
                luau=luau,
                luau_compile=TOOLS.find_luau_compile(),
                ffmpeg=TOOLS.find_ffmpeg(),
                rojo=TOOLS.find_rojo(),
                selene=TOOLS.find_selene(),
                luau_lsp=TOOLS.find_luau_lsp(),
                sample=CLI.SAMPLE_RBXLX if os.path.isfile(CLI.SAMPLE_RBXLX) else None,
            )))
        if path == "/api/runs":
            return self._send(*_json_bytes(dict(runs=list_runs())))
        if path.startswith("/api/job/"):
            job_id = path.split("/")[-1]
            with _jobs_lock:
                job = _jobs.get(job_id)
            if not job:
                return self._send(*_json_bytes(dict(error="unknown job"), 404))
            slim = {k: v for k, v in job.items() if k != "report"}
            if job.get("report"):
                r = job["report"]
                slim["summary"] = dict(
                    verdict=r.get("verdict"),
                    blockers=r.get("blockers") or [],
                    warnings=r.get("warnings") or [],
                    gate_checks=r.get("gate_checks") or [],
                    gamepad_audit=r.get("gamepad_audit"),
                    notes=r.get("notes") or [],
                    runtime_s=r.get("runtime_s"),
                    mode=r.get("mode"),
                )
            return self._send(*_json_bytes(slim))
        if path.startswith("/files/"):
            rel = path[len("/files/"):]
            full = _safe_under(HERE, rel)
            if not full or not os.path.isfile(full):
                # also allow absolute-looking paths under a run out dir recorded on jobs
                return self._send(404, "text/plain", b"not found")
            return self._file(full, self._ctype(full))
        if path.startswith("/gui/"):
            full = _safe_under(GUI_DIR, path[len("/gui/"):])
            if full and os.path.isfile(full):
                return self._file(full, self._ctype(full))
        return self._send(404, "text/plain", b"not found")

    def do_POST(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path == "/api/run":
            try:
                data = self._read_json()
            except Exception as e:
                return self._send(*_json_bytes(dict(error="bad json: %s" % e), 400))
            target = (data.get("target") or "").strip() or "sample"
            mode = data.get("mode") or "smoke"
            if mode not in ("smoke", "full"):
                mode = "smoke"
            try:
                project, rbxlx, name = CLI.resolve_target(target)
            except SystemExit as e:
                return self._send(*_json_bytes(dict(error=str(e)), 400))
            stamp = time.strftime("%Y%m%d-%H%M%S")
            out_dir = os.path.join(RUNS_INDEX, "%s-%s-%s" % (name, mode, stamp))
            job_id = uuid.uuid4().hex[:12]
            job = dict(id=job_id, status="queued", target=target, mode=mode, out=out_dir, log="", verdict=None)
            with _jobs_lock:
                _jobs[job_id] = job
            t = threading.Thread(target=run_job, args=(job_id, target, mode, out_dir), daemon=True)
            t.start()
            return self._send(*_json_bytes(dict(job_id=job_id, out=out_dir)))
        if path == "/api/upload":
            return self._handle_upload()
        return self._send(404, "text/plain", b"not found")

    def _handle_upload(self):
        ctype = self.headers.get("Content-Type", "")
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        os.makedirs(UPLOADS, exist_ok=True)
        filename = "upload.rbxlx"
        body = raw
        if "multipart/form-data" in ctype:
            # minimal multipart parser: find filename and payload
            try:
                bound = ctype.split("boundary=", 1)[1].strip().encode("ascii", "ignore")
            except Exception:
                return self._send(*_json_bytes(dict(error="missing multipart boundary"), 400))
            parts = raw.split(b"--" + bound)
            for part in parts:
                if b"filename=" not in part:
                    continue
                header, _, payload = part.partition(b"\r\n\r\n")
                if not payload:
                    continue
                payload = payload.rstrip(b"\r\n")
                if payload.endswith(b"--"):
                    payload = payload[:-2]
                disp = header.decode("utf-8", "replace")
                if 'filename="' in disp:
                    filename = disp.split('filename="', 1)[1].split('"', 1)[0]
                body = payload
                break
        filename = os.path.basename(filename) or "upload.rbxlx"
        if not filename.lower().endswith(".rbxlx"):
            return self._send(*_json_bytes(dict(error="Please upload a .rbxlx file (File > Save to File As in Studio)."), 400))
        dest = os.path.join(UPLOADS, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), filename))
        with open(dest, "wb") as f:
            f.write(body)
        return self._send(*_json_bytes(dict(path=dest, name=filename)))

    def _ctype(self, path):
        ext = os.path.splitext(path)[1].lower()
        return {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript",
            ".css": "text/css",
            ".json": "application/json",
            ".md": "text/markdown; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".mp4": "video/mp4",
            ".svg": "image/svg+xml",
        }.get(ext, "application/octet-stream")

    def _file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            return self._send(404, "text/plain", b"not found")
        return self._send(200, ctype, body)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="roblox-qa gui", description="Open the local Roblox QA web GUI.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    os.makedirs(RUNS_INDEX, exist_ok=True)
    os.makedirs(GUI_DIR, exist_ok=True)
    httpd = ThreadingHTTPServer((a.host, a.port), Handler)
    url = "http://%s:%d/" % (a.host, a.port)
    print("Roblox QA GUI: %s" % url, flush=True)
    print("Leave this window open while you use the page. Close it to stop.", flush=True)
    if not a.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nGUI stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
