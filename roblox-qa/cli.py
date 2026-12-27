#!/usr/bin/env python3
"""Beginner-friendly entry point for roblox-qa.

  roblox-qa check path/to/Game.rbxlx
  roblox-qa check path/to/rojo-project --mode full
  roblox-qa check sample
  roblox-qa gui

The older flag style (`--project` / `--rbxlx` / `--out`) still works.
Never modifies the project and never publishes.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SAMPLE_RBXLX = os.path.join(HERE, "sample", "SampleGame.rbxlx")
SAMPLE_DIR = os.path.join(HERE, "sample")


def _is_rbxlx(path):
    return os.path.isfile(path) and path.lower().endswith(".rbxlx")


def resolve_target(target):
    """Return (project_dir or None, rbxlx path or None, display name)."""
    if not target or target in (".",):
        target = os.getcwd()
    if target.lower() in ("sample", "samples"):
        if os.path.isfile(SAMPLE_RBXLX):
            return SAMPLE_DIR, SAMPLE_RBXLX, "sample"
        raise SystemExit("Sample place not found at %s" % SAMPLE_RBXLX)
    path = os.path.abspath(os.path.expanduser(target))
    if _is_rbxlx(path):
        return os.path.dirname(path), path, os.path.splitext(os.path.basename(path))[0]
    if os.path.isdir(path):
        rbxlx = None
        try:
            import scanner as SC
            rbxlx = SC.find_rbxlx(path, None)
        except Exception:
            rbxlx = None
        return path, rbxlx, os.path.basename(path.rstrip(os.sep)) or "game"
    if os.path.isfile(path) and path.lower().endswith(".rbxl"):
        raise SystemExit(
            "Binary .rbxl places are not supported yet. In Roblox Studio use File > Save to File As and pick .rbxlx (XML)."
        )
    raise SystemExit("Could not find a .rbxlx file or project folder at: %s" % target)


def default_out(target_path, name, mode):
    if target_path and os.path.isfile(target_path):
        base = os.path.dirname(os.path.abspath(target_path))
    elif target_path and os.path.isdir(target_path):
        base = os.path.abspath(target_path)
    else:
        base = os.getcwd()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return os.path.join(base, "qa-runs", "%s-%s-%s" % (name, mode, stamp))


def cmd_check(argv):
    ap = argparse.ArgumentParser(
        prog="roblox-qa check",
        description="Run Roblox QA on a .rbxlx place or a Rojo project folder. Never publishes.",
    )
    ap.add_argument("target", nargs="?", default=".", help=".rbxlx file, Rojo project folder, or 'sample'")
    ap.add_argument("--mode", choices=["smoke", "full"], default="smoke", help="smoke (fast) or full (UI squad play-test, soak)")
    ap.add_argument("--out", help="output folder (default: <game>/qa-runs/<name>-<mode>-<time>)")
    ap.add_argument("--rbxlx", help="explicit .rbxlx when target is a project folder")
    ap.add_argument("--baseline", help="previous qa_report.json to diff against")
    ap.add_argument("--changed-only", action="store_true")
    ap.add_argument("--chaos", action="store_true")
    ap.add_argument("--verify-live-assets", action="store_true")
    ap.add_argument("--telemetry")
    ap.add_argument("--squad-seconds", type=float, default=45)
    ap.add_argument("--round-seconds", type=float, default=30)
    ap.add_argument("--no-project-tests", action="store_true")
    ap.add_argument("--timeout", type=int, default=1200)
    ap.add_argument("--no-datastore-test", action="store_true")
    ap.add_argument("--no-spec-tests", action="store_true")
    ap.add_argument("--specs-dir", action="append", default=[])
    ap.add_argument("--no-typecheck", action="store_true")
    ap.add_argument("--no-gamepad-audit", action="store_true")
    ap.add_argument("--no-exploit-fuzz", action="store_true")
    ap.add_argument("--no-race-test", action="store_true")
    ap.add_argument("--soak", action="store_true")
    ap.add_argument("--no-soak", action="store_true")
    ap.add_argument("--soak-rounds", type=int, default=None)
    ap.add_argument("--soak-round-seconds", type=float, default=6)
    ap.add_argument("--no-hud-diff", action="store_true")
    ap.add_argument("--hud-diff-threshold", type=float, default=5.0)
    ap.add_argument("--no-coverage", action="store_true")
    # Open Cloud flags (optional; keys only from env)
    import cloud_runner as CLOUD
    CLOUD.add_arguments(ap)
    a = ap.parse_args(argv)

    project, rbxlx, name = resolve_target(a.target)
    if a.rbxlx:
        rbxlx = os.path.abspath(a.rbxlx)
        if not project:
            project = os.path.dirname(rbxlx)
    out = os.path.abspath(a.out) if a.out else default_out(rbxlx or project, name, a.mode)

    forwarded = ["--out", out, "--mode", a.mode, "--timeout", str(a.timeout),
                 "--squad-seconds", str(a.squad_seconds), "--round-seconds", str(a.round_seconds),
                 "--soak-round-seconds", str(a.soak_round_seconds),
                 "--hud-diff-threshold", str(a.hud_diff_threshold)]
    if project:
        forwarded += ["--project", project]
    if rbxlx:
        forwarded += ["--rbxlx", rbxlx]
    if a.baseline:
        forwarded += ["--baseline", a.baseline]
    if a.telemetry:
        forwarded += ["--telemetry", a.telemetry]
    if a.soak_rounds is not None:
        forwarded += ["--soak-rounds", str(a.soak_rounds)]
    for flag, dest in (
        ("--changed-only", a.changed_only),
        ("--chaos", a.chaos),
        ("--verify-live-assets", a.verify_live_assets),
        ("--no-project-tests", a.no_project_tests),
        ("--no-datastore-test", a.no_datastore_test),
        ("--no-spec-tests", a.no_spec_tests),
        ("--no-typecheck", a.no_typecheck),
        ("--no-gamepad-audit", a.no_gamepad_audit),
        ("--no-exploit-fuzz", a.no_exploit_fuzz),
        ("--no-race-test", a.no_race_test),
        ("--soak", a.soak),
        ("--no-soak", a.no_soak),
        ("--no-hud-diff", a.no_hud_diff),
        ("--no-coverage", a.no_coverage),
        ("--cloud", getattr(a, "cloud", False)),
        ("--cloud-dry-run", getattr(a, "cloud_dry_run", False)),
        ("--allow-staging-upload", getattr(a, "allow_staging_upload", False)),
    ):
        if dest:
            forwarded.append(flag)
    for d in a.specs_dir or []:
        forwarded += ["--specs-dir", d]
    for opt in ("cloud_universe", "cloud_place", "cloud_key_env", "cloud_version", "cloud_script", "cloud_timeout"):
        val = getattr(a, opt, None)
        if val not in (None, False, ""):
            forwarded += ["--" + opt.replace("_", "-"), str(val)]

    print("roblox-qa check  target=%s  mode=%s" % (a.target, a.mode), flush=True)
    print("output: %s" % out, flush=True)
    import run_qa
    sys.argv = ["roblox-qa"] + forwarded
    return run_qa.main()


def cmd_gui(argv):
    import gui_server
    return gui_server.main(argv)


def print_help():
    print(
        """roblox-qa — local Roblox game checker (no AI, never publishes)

  roblox-qa check sample
  roblox-qa check path/to/Game.rbxlx
  roblox-qa check path/to/rojo-project --mode full
  roblox-qa gui

Modes:
  smoke  static scans, boot, fuzz, DataStore, gamepad, exploit/race tests (default)
  full   smoke plus UI squad play-test stills/video, leak watch, soak, chaos

Setup:  setup.bat (Windows) or ./setup.sh (macOS/Linux)
GUI:    start-gui.bat or  roblox-qa gui
"""
    )


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print_help()
        return 0
    cmd = argv[0]
    if cmd == "check":
        return cmd_check(argv[1:])
    if cmd == "gui":
        return cmd_gui(argv[1:])
    # Backward compatible: roblox-qa --project ... --out ...
    if cmd.startswith("-"):
        import run_qa
        sys.argv = ["roblox-qa"] + argv
        return run_qa.main()
    print("Unknown command: %s\n" % cmd, file=sys.stderr)
    print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
