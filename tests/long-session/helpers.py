"""Shared fixtures: isolated environment, synthetic transcripts, fake git repos."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLUGIN = os.path.join(REPO, "plugins", "long-session")
SCRIPTS = os.path.join(PLUGIN, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

ENV_KEYS = ("LONG_SESSION_USER_CONFIG", "LONG_SESSION_STATE_DIR", "CLAUDE_PROJECT_DIR",
            "CLAUDE_PLUGIN_DATA", "CLAUDE_CONFIG_DIR")


class IsolatedTest(unittest.TestCase):
    """Each test gets a temp dir, its own user config path and state dir."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="ls-test-"))
        self.saved_env = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        self.user_config = os.path.join(self.tmp, "user-config.json")
        os.environ["LONG_SESSION_USER_CONFIG"] = self.user_config
        os.environ["LONG_SESSION_STATE_DIR"] = os.path.join(self.tmp, "state")

    def tearDown(self):
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -------------------------------------------------------------- files

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def write(self, rel, text):
        full = self.path(rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)
        return full

    def write_json(self, rel, obj):
        return self.write(rel, json.dumps(obj))

    # -------------------------------------------------------------- transcripts

    @staticmethod
    def assistant(inp=0, write=0, read=0, sidechain=False):
        return {"type": "assistant", "isSidechain": sidechain, "message": {"role": "assistant", "usage": {
            "input_tokens": inp, "cache_creation_input_tokens": write,
            "cache_read_input_tokens": read, "output_tokens": 50}}}

    @staticmethod
    def user(text="hi"):
        return {"type": "user", "isSidechain": False, "message": {"role": "user", "content": text}}

    @staticmethod
    def compact(post=None):
        meta = {"trigger": "auto", "preTokens": 200000}
        if post is not None:
            meta["postTokens"] = post
        return {"type": "system", "subtype": "compact_boundary", "isSidechain": False, "compactMetadata": meta}

    def transcript(self, records, name="t.jsonl", padding=0):
        full = self.path(name)
        with open(full, "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")
            if padding:
                pad = json.dumps(self.user("x" * 1000)) + "\n"
                for _ in range(padding):
                    f.write(pad)
        return full

    # -------------------------------------------------------------- git

    def git(self, cwd, *args):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", HOME=self.tmp)
        return subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"] + list(args),
            cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
        ).stdout.decode()

    def make_repo(self, rel="repo"):
        root = self.path(rel)
        os.makedirs(root, exist_ok=True)
        self.git(root, "init", "-q")
        return root

    # -------------------------------------------------------------- running hooks

    def run_script(self, script, args=(), stdin="", env_extra=None):
        env = dict(os.environ, HOME=self.tmp)
        if env_extra:
            env.update(env_extra)
        res = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, script)] + list(args),
            input=stdin.encode() if isinstance(stdin, str) else stdin,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=self.tmp, timeout=30,
        )
        return res.returncode, res.stdout.decode(), res.stderr.decode()
