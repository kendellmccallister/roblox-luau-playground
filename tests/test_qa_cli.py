#!/usr/bin/env python3
"""End-to-end tests for the portable roblox-qa CLI."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
QA = os.path.join(ROOT, "roblox-qa")
sys.path.insert(0, QA)

import tools  # noqa: E402
import cli  # noqa: E402


def python():
    venv = os.path.join(QA, ".venv", "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python")
    if os.path.isfile(venv):
        return venv
    return sys.executable


class TestPortableTools(unittest.TestCase):
    def test_no_workspace_hardcodes_in_python(self):
        bad = []
        for dirpath, dirnames, filenames in os.walk(QA):
            dirnames[:] = [d for d in dirnames if d not in (".tools", ".venv", "runs", "harness", "__pycache__")]
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                path = os.path.join(dirpath, fn)
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                if "/workspace/" in text:
                    bad.append(path)
        self.assertEqual(bad, [], "machine-specific /workspace paths remain: %s" % bad)

    def test_alias_scopes_folded_in(self):
        import alias_scopes
        import scanner
        self.assertTrue(callable(alias_scopes.tokenize))
        self.assertIs(scanner.tokenize, alias_scopes.tokenize)

    def test_playground_entry_unchanged_name(self):
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "index.html")))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, ".nojekyll")))

    def test_sample_place_exists(self):
        self.assertTrue(os.path.isfile(cli.SAMPLE_RBXLX), "run sample/make_sample.py")


@unittest.skipUnless(tools.find_luau(), "luau CLI not installed")
class TestCheckSample(unittest.TestCase):
    def test_check_sample_smoke(self):
        with tempfile.TemporaryDirectory() as td:
            cmd = [python(), os.path.join(QA, "cli.py"), "check", "sample", "--mode", "smoke", "--out", td,
                   "--no-typecheck", "--timeout", "300"]
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PATH"] = os.path.join(QA, ".tools", "bin") + os.pathsep + env.get("PATH", "")
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=360)
            report_path = os.path.join(td, "qa_report.json")
            self.assertTrue(os.path.isfile(report_path), "missing report\nstdout:\n%s\nstderr:\n%s" % (r.stdout, r.stderr))
            with open(report_path, encoding="utf-8") as fh:
                report = json.load(fh)
            self.assertIn(report.get("verdict"), ("PASS", "PASS_WITH_WARNINGS", "FAIL"))
            self.assertTrue(os.path.isfile(os.path.join(td, "REPORT.md")))
            self.assertFalse(report.get("safety", {}).get("published", True))
            # Sample is intentionally simple; boot should not be a missing-luau failure.
            ids = [b.get("id") for b in report.get("blockers") or []]
            self.assertNotIn("LUAU_MISSING", ids)
            self.assertNotIn("HARNESS_BOOT_FAILED", ids)


if __name__ == "__main__":
    unittest.main()
