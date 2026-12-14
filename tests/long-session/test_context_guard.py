import json
import os
import re
import unittest

from helpers import PLUGIN, IsolatedTest

import context_guard as G
import lscommon as C


class MeasureTest(IsolatedTest):
    def test_sums_input_cache_write_and_cache_read(self):
        t = self.transcript([self.user(), self.assistant(10, 2000, 150000)])
        self.assertEqual(G.last_ctx(t), 152010)

    def test_uses_latest_main_call_and_skips_sidechain(self):
        t = self.transcript([
            self.assistant(1, 0, 90000),
            self.assistant(1, 0, 120000),
            self.assistant(1, 0, 5000, sidechain=True),
        ])
        self.assertEqual(G.last_ctx(t), 120001)

    def test_skips_zero_usage_records(self):
        t = self.transcript([self.assistant(1, 0, 80000), self.assistant(0, 0, 0)])
        self.assertEqual(G.last_ctx(t), 80001)

    def test_compaction_after_last_call_uses_post_tokens(self):
        t = self.transcript([self.assistant(1, 0, 190000), self.compact(post=16000)])
        self.assertEqual(G.last_ctx(t), 16000)

    def test_compaction_without_post_tokens_means_unknown(self):
        t = self.transcript([self.assistant(1, 0, 190000), self.compact()])
        self.assertEqual(G.last_ctx(t), 0)

    def test_call_after_compaction_wins(self):
        t = self.transcript([self.assistant(1, 0, 190000), self.compact(post=16000), self.assistant(1, 0, 30000)])
        self.assertEqual(G.last_ctx(t), 30001)

    def test_finds_usage_behind_a_large_tail(self):
        # ~1.1 MB of user lines after the last assistant call: needs a wider window than 512 KB
        t = self.transcript([self.assistant(1, 0, 160000)], padding=1100)
        self.assertEqual(G.last_ctx(t), 160001)

    def test_scan_is_bounded(self):
        t = self.transcript([self.assistant(1, 0, 160000)], padding=1100)
        self.assertEqual(G.last_ctx(t, max_scan_bytes=200000), 0)

    def test_missing_or_garbage_transcript(self):
        self.assertEqual(G.last_ctx(self.path("nope.jsonl")), 0)
        self.assertEqual(G.last_ctx(""), 0)
        bad = self.write("bad.jsonl", '{"type":"assistant","usage" broken\n\x00\x01not json\n')
        self.assertEqual(G.last_ctx(bad), 0)


class BandTest(IsolatedTest):
    def nag(self, ctx, repeat="band"):
        return G.should_nag(ctx, 150000, 50000, repeat, "session-1")

    def test_below_threshold_never_nags(self):
        self.assertFalse(self.nag(149999))

    def test_nags_once_per_band(self):
        self.assertTrue(self.nag(150000))     # enters band 0
        self.assertFalse(self.nag(160000))    # still band 0
        self.assertFalse(self.nag(199999))
        self.assertTrue(self.nag(200000))     # band 1
        self.assertFalse(self.nag(210000))
        self.assertTrue(self.nag(320000))     # jumps to band 3

    def test_drop_below_threshold_resets(self):
        self.assertTrue(self.nag(170000))
        self.assertFalse(self.nag(20000))     # e.g. after compaction
        self.assertTrue(self.nag(155000))     # crossing again nags again

    def test_repeat_every(self):
        self.assertTrue(self.nag(170000, "every"))
        self.assertTrue(self.nag(171000, "every"))

    def test_sessions_are_independent(self):
        self.assertTrue(G.should_nag(170000, 150000, 50000, "band", "a"))
        self.assertTrue(G.should_nag(170000, 150000, 50000, "band", "b"))

    def test_first_crossing_stores_band_zero_as_the_readme_shows(self):
        self.assertTrue(self.nag(150000))
        stored = C.read_json(G._state_file("session-1"))
        self.assertEqual(stored["band"], 0)
        with open(os.path.join(PLUGIN, "README.md"), encoding="utf-8") as f:
            example = re.search(r'`(\{"band": -?\d+, "t": \d+\})`', f.read())
        self.assertIsNotNone(example)
        self.assertEqual(json.loads(example.group(1))["band"], stored["band"])


class BuildMessagesTest(IsolatedTest):
    def data(self, ctx, **extra):
        t = self.transcript([self.assistant(0, 0, ctx)])
        d = {"session_id": "s1", "transcript_path": t, "cwd": self.tmp, "prompt": "continue"}
        d.update(extra)
        return d

    def cfg(self, override=None):
        return C.deep_merge(C.DEFAULTS, override or {})

    def test_prompt_over_threshold(self):
        msgs = G.build_messages("prompt", self.data(160000), self.cfg())
        self.assertEqual(len(msgs), 1)
        self.assertIn("long-session:handoff", msgs[0])
        self.assertIn("160k", msgs[0])

    def test_prompt_no_nag_on_second_prompt_in_same_band(self):
        d = self.data(160000)
        self.assertTrue(G.build_messages("prompt", d, self.cfg()))
        self.assertEqual(G.build_messages("prompt", d, self.cfg()), [])

    def test_prompt_under_threshold(self):
        self.assertEqual(G.build_messages("prompt", self.data(149000), self.cfg()), [])

    def test_plan_uses_lower_threshold_and_repeats(self):
        d = self.data(110000, tool_name="ExitPlanMode")
        self.assertIn("plan was just approved", G.build_messages("plan", d, self.cfg())[0])
        self.assertEqual(len(G.build_messages("plan", d, self.cfg())), 1)
        self.assertEqual(G.build_messages("plan", self.data(90000, tool_name="ExitPlanMode"), self.cfg()), [])

    def test_plan_ignores_other_tools(self):
        self.assertEqual(G.build_messages("plan", self.data(110000, tool_name="Bash"), self.cfg()), [])

    def test_subagent_is_skipped(self):
        self.assertEqual(G.build_messages("prompt", self.data(300000, agent_id="a1", agent_type="Explore"), self.cfg()), [])
        self.assertEqual(G.build_messages("plan", self.data(300000, agent_id="a1"), self.cfg()), [])

    def test_disabled(self):
        self.assertEqual(G.build_messages("prompt", self.data(300000), self.cfg({"enabled": False})), [])
        self.assertEqual(G.build_messages("prompt", self.data(300000), self.cfg({"context": {"enabled": False}})), [])

    def test_heavy_tools_off_by_default(self):
        d = self.data(80000, prompt="open the browser and check the dashboard")
        self.assertEqual(G.build_messages("prompt", d, self.cfg()), [])

    def test_heavy_tools_keyword(self):
        cfg = self.cfg({"heavy_tools": {"enabled": True}})
        d = self.data(80000, prompt="Open the Browser and check the page")
        msgs = G.build_messages("prompt", d, cfg)
        self.assertEqual(len(msgs), 1)
        self.assertIn("subagent", msgs[0])
        self.assertEqual(G.build_messages("prompt", self.data(50000, prompt="use the browser"), cfg), [])

    def test_heavy_tools_whole_word(self):
        self.assertFalse(G.keyword_hit("the browsers list", ["browser"], True))
        self.assertTrue(G.keyword_hit("the browsers list", ["browser"], False))
        self.assertTrue(G.keyword_hit("please log in to the site", ["log in to"], True))
        self.assertFalse(G.keyword_hit("", ["browser"], True))


class HookEndToEndTest(IsolatedTest):
    def test_prompt_hook_emits_user_prompt_submit_json(self):
        t = self.transcript([self.assistant(5, 1000, 170000)])
        stdin = json.dumps({"session_id": "e2e", "transcript_path": t, "cwd": self.tmp,
                            "hook_event_name": "UserPromptSubmit", "prompt": "next"})
        code, out, err = self.run_script("context_guard.py", ["prompt"], stdin)
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("handoff", payload["hookSpecificOutput"]["additionalContext"])
        # same band again: silent
        code, out, _ = self.run_script("context_guard.py", ["prompt"], stdin)
        self.assertEqual((code, out), (0, ""))

    def test_plan_hook_emits_post_tool_use_json(self):
        t = self.transcript([self.assistant(5, 1000, 120000)])
        stdin = json.dumps({"session_id": "e2e", "transcript_path": t, "cwd": self.tmp,
                            "hook_event_name": "PostToolUse", "tool_name": "ExitPlanMode",
                            "tool_input": {}, "tool_response": {"plan": "x", "filePath": "p.md"}})
        code, out, _ = self.run_script("context_guard.py", ["plan"], stdin)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["hookEventName"], "PostToolUse")

    def test_project_config_raises_threshold(self):
        # The project is a folder under HOME (run_script sets HOME to self.tmp).
        self.write_json("proj/.claude/long-session.json", {"context": {"long_threshold": 500000}})
        t = self.transcript([self.assistant(5, 1000, 170000)])
        stdin = json.dumps({"session_id": "e2e2", "transcript_path": t, "cwd": self.path("proj"), "prompt": "x"})
        self.assertEqual(self.run_script("context_guard.py", ["prompt"], stdin)[:2], (0, ""))

    def test_broken_input_is_silent(self):
        for stdin in ["", "not json", "[1,2]", '{"transcript_path": 5}', '{"transcript_path": "/nonexistent/x"}',
                      b"\xff\xfe\x00"]:
            code, out, err = self.run_script("context_guard.py", ["prompt"], stdin)
            self.assertEqual((code, out, err), (0, "", ""), stdin)
        code, out, err = self.run_script("context_guard.py", ["bogus-mode"], "{}")
        self.assertEqual((code, out, err), (0, "", ""))

    def test_broken_config_falls_back_to_defaults(self):
        self.write("proj/.claude/long-session.json", "{ not json")
        with open(self.user_config, "w") as f:
            f.write('{"context": {"long_threshold": "high", "band_size": null}}')
        t = self.transcript([self.assistant(5, 1000, 170000)])
        stdin = json.dumps({"session_id": "e2e3", "transcript_path": t, "cwd": self.path("proj"), "prompt": "x"})
        code, out, _ = self.run_script("context_guard.py", ["prompt"], stdin)
        self.assertEqual(code, 0)
        self.assertIn("UserPromptSubmit", out)


if __name__ == "__main__":
    unittest.main()
