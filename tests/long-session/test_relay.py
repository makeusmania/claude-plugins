"""The relay's settings, handoff check and hand-off of reminders, and its module tests."""
import json
import os
import shutil
import subprocess
import unittest

from helpers import PLUGIN, IsolatedTest

import context_guard
import lscommon as C
import relay_info


class RelayTest(IsolatedTest):
    def test_off_by_default(self):
        self.assertFalse(relay_info.settings(C.load_config(None))["enabled"])

    def test_user_file_turns_it_on_and_a_project_file_cannot(self):
        root = self.make_repo()
        self.write_json("repo/.claude/long-session.json", {"relay": {"enabled": True, "max_sessions": 40}})
        got = relay_info.settings(C.load_config(root))
        self.assertEqual((got["enabled"], got["max_sessions"]), (False, 10))
        self.write_json("user-config.json", {"relay": {"enabled": True}})
        self.assertTrue(relay_info.settings(C.load_config(root))["enabled"])
        self.write_json("user-config.json", {"enabled": False, "relay": {"enabled": True}})
        self.assertFalse(relay_info.settings(C.load_config(root))["enabled"])

    def test_settings_are_held_to_a_range(self):
        self.write_json("user-config.json", {"relay": {"max_sessions": 9999, "countdown_seconds": 0, "threshold": "x"}})
        got = relay_info.settings(C.load_config(None))
        self.assertEqual((got["max_sessions"], got["countdown_seconds"], got["threshold"]), (50, 3, 150000))

    def test_check_accepts_only_a_filled_file_inside_the_project(self):
        root = self.make_repo()
        self.write("repo/docs/handoffs/a.md", "# Handoff\n")
        self.write("repo/empty.md", "\n")
        self.write("outside.md", "x")
        os.symlink(self.path("outside.md"), os.path.join(root, "link.md"))
        good = relay_info.check("docs/handoffs/a.md", root)
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["path"], "docs/handoffs/a.md")
        for bad in ("", "none.md", "empty.md", "../outside.md", self.path("outside.md"), "link.md"):
            self.assertFalse(relay_info.check(bad, root)["ok"], bad)

    def test_reminders_are_quiet_only_where_the_relay_speaks(self):
        t = self.transcript([self.assistant(5, 1000, 170000)])
        cfg = C.load_config(None)
        data = {"session_id": "one", "transcript_path": t, "prompt": "next"}
        context_guard.write_relay("one", "ready")
        self.assertEqual(context_guard.build_messages("plan", data, cfg), [])
        self.assertEqual(len(context_guard.build_messages("prompt", dict(data), cfg)), 1)
        context_guard.write_relay("one", "armed")
        self.assertEqual(context_guard.build_messages("prompt", data, cfg), [])
        self.assertEqual(context_guard.build_messages("plan", data, cfg), [])
        self.assertEqual(len(context_guard.build_messages("plan", dict(data, session_id="two"), cfg)), 1)
        context_guard.write_relay("one", "off")
        self.assertEqual(len(context_guard.build_messages("plan", data, cfg)), 1)

    @unittest.skipUnless(shutil.which("claude"), "needs the claude command")
    def test_module(self):
        copy = self.path("plugin")
        shutil.copytree(PLUGIN, copy, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(os.path.join(os.path.dirname(__file__), "relay.test.ts"), os.path.join(copy, "hooks"))
        res = subprocess.run(["claude", "plugin", "test", copy], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=120)
        self.assertEqual(res.returncode, 0, res.stdout.decode()[-3000:])


if __name__ == "__main__":
    unittest.main()
