"""Running the scripts adds nothing to the plugin folder (no __pycache__)."""
import json
import os
import shutil
import subprocess
import sys
import unittest

from helpers import SCRIPTS, IsolatedTest


class FootprintTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.scripts = self.path("plugin", "scripts")
        shutil.copytree(SCRIPTS, self.scripts, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.env = dict(os.environ, HOME=self.tmp)
        for key in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"):
            self.env.pop(key, None)

    def run_copy(self, script, args=(), stdin=""):
        res = subprocess.run(
            [sys.executable, os.path.join(self.scripts, script)] + list(args),
            input=stdin.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=self.env, cwd=self.tmp, timeout=30,
        )
        return res.returncode, res.stdout.decode()

    def test_scripts_write_no_bytecode(self):
        root = self.make_repo()
        self.write("repo/CLAUDE.md", "x\n" * 250)
        t = self.transcript([self.assistant(5, 1000, 170000)])
        code, out = self.run_copy("board.py", [], json.dumps({"cwd": root, "source": "startup"}))
        self.assertIn("SessionStart", out)
        code, out = self.run_copy("board.py", ["--print", "--root", root])
        self.assertIn("Session board", out)
        code, out = self.run_copy("context_guard.py", ["prompt"], json.dumps(
            {"session_id": "fp", "transcript_path": t, "cwd": root, "prompt": "next"}))
        self.assertIn("UserPromptSubmit", out)
        code, out = self.run_copy("handoff_info.py", ["--root", root])
        self.assertIn("project root:", out)
        code, out = self.run_copy("budget.py", ["--root", root])
        self.assertEqual(code, 1, out)
        found = [d for d, dirs, files in os.walk(self.path("plugin"))
                 if "__pycache__" in dirs or any(f.endswith(".pyc") for f in files)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
