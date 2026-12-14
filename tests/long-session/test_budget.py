import json
import os
import unittest

from helpers import IsolatedTest

import budget as B
import lscommon as C


def lines(n, width=10):
    return "".join("x" * width + "\n" for _ in range(n))


class MeasureTest(IsolatedTest):
    def test_measure_counts(self):
        p = self.write("a.md", "one\ntwo\nthree")
        m = B.measure(p, True)
        self.assertEqual(m["lines"], 3)
        self.assertEqual(m["bytes"], 13)
        self.assertEqual(m["tokens"], round(13 / 4.0))  # 13 ASCII characters

    def test_non_ascii_tokens_count_more(self):
        p = self.write("b.md", "é" * 40)
        self.assertEqual(B.measure(p, True)["tokens"], 40)

    def test_bytes_only_when_text_not_needed(self):
        p = self.write("c.md", "abc\n")
        self.assertEqual(B.measure(p, False), {"bytes": 4})


class CheckTest(IsolatedTest):
    def cfg(self, override=None):
        return C.deep_merge(C.DEFAULTS, override or {})

    def test_pass_and_fail_in_git_repo(self):
        root = self.make_repo()
        self.write("repo/CLAUDE.md", lines(150))
        self.write("repo/pkg/CLAUDE.md", lines(250))
        self.write("repo/.claude/skills/s/SKILL.md", lines(10))
        self.write("repo/node_modules/x/CLAUDE.md", lines(999))
        self.write("repo/.gitignore", "ignored/\n")
        self.write("repo/ignored/CLAUDE.md", lines(999))
        results, checked, truncated = B.check(root, self.cfg())
        over = B.summary_lines(results)
        self.assertFalse(truncated)
        self.assertEqual(checked, 3)
        self.assertEqual(len(over), 1)
        self.assertTrue(over[0].startswith("pkg/CLAUDE.md: lines 250 > 200"))

    def test_token_limit(self):
        root = self.path("plain")
        self.write("plain/CLAUDE.md", lines(100, width=300))  # ~7.5k tokens, 100 lines
        over = B.summary_lines(B.check(root, self.cfg())[0])
        self.assertEqual(len(over), 1)
        self.assertIn("tokens", over[0])

    def test_walk_without_git_skips_dependency_dirs(self):
        root = self.path("plain")
        self.write("plain/CLAUDE.md", lines(10))
        self.write("plain/node_modules/CLAUDE.md", lines(999))
        results, checked, truncated = B.check(root, self.cfg())
        self.assertEqual(checked, 1)
        self.assertFalse(truncated)
        self.assertEqual(B.summary_lines(results), [])

    def test_file_cap_is_reported_in_git_repo_and_walk(self):
        # z/CLAUDE.md is over budget but sorts after the cap: the check must say it is incomplete.
        for rel, root in (("repo", self.make_repo()), ("plain", self.path("plain"))):
            for i in range(5):
                self.write("{}/a{}.txt".format(rel, i), "x\n")
            self.write(rel + "/z/CLAUDE.md", lines(300))
            results, checked, truncated = B.check(root, self.cfg({"budget": {"max_files": 3}}))
            self.assertTrue(truncated, rel)
            self.assertEqual(B.summary_lines(results), [], rel)
            results, checked, truncated = B.check(root, self.cfg({"budget": {"max_files": 6}}))
            self.assertFalse(truncated, rel)  # exactly at the cap is complete
            self.assertEqual(len(B.summary_lines(results)), 1, rel)

    def test_custom_rule_exclude_and_disable(self):
        root = self.path("plain")
        self.write("plain/docs/big.md", "x" * 5000)
        self.write("plain/docs/archive/old.md", "x" * 5000)
        self.write("plain/CLAUDE.md", lines(300))
        cfg = self.cfg({"budget": {"rules": {
            "claude-md": {"enabled": False},
            "docs": {"paths": ["docs/**/*.md"], "exclude": ["docs/archive/**"], "max_bytes": 4096}}}})
        over = B.summary_lines(B.check(root, cfg)[0])
        self.assertEqual(over, ["docs/big.md: bytes 5000 > 4096 (rule docs)"])

    def test_rule_without_limits_is_ignored(self):
        cfg = self.cfg({"budget": {"rules": {"claude-md": {"max_lines": None, "max_tokens": "big"}}}})
        self.assertNotIn("claude-md", [r["name"] for r in B.active_rules(cfg)])


class CliTest(IsolatedTest):
    def test_exit_codes(self):
        root = self.path("proj")
        self.write("proj/CLAUDE.md", lines(10))
        code, out, _ = self.run_script("budget.py", ["--root", root])
        self.assertEqual(code, 0, out)
        self.assertIn("0 over budget", out)

        self.write("proj/CLAUDE.md", lines(201))
        code, out, _ = self.run_script("budget.py", ["--root", root])
        self.assertEqual(code, 1)
        self.assertIn("OVER CLAUDE.md: lines 201 > 200", out)

    def test_json_and_all(self):
        root = self.path("proj")
        self.write("proj/CLAUDE.md", lines(201))
        self.write("proj/sub/CLAUDE.md", lines(1))
        code, out, _ = self.run_script("budget.py", ["--root", root, "--json", "--all"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["checked"], 2)
        self.assertEqual(data["over"], 1)
        self.assertEqual(len(data["results"]), 2)
        code, out, _ = self.run_script("budget.py", ["--root", root, "--all"])
        self.assertIn("OVER CLAUDE.md", out)
        self.assertIn("ok   sub/CLAUDE.md", out)

    def test_project_config_and_extra_config(self):
        root = self.path("proj")
        self.write("proj/CLAUDE.md", lines(120))
        self.write_json("proj/.claude/long-session.json", {"budget": {"rules": {"claude-md": {"max_lines": 100}}}})
        self.assertEqual(self.run_script("budget.py", ["--root", root])[0], 1)
        extra = self.write_json("ci.json", {"budget": {"rules": {"claude-md": {"max_lines": 500}}}})
        self.assertEqual(self.run_script("budget.py", ["--root", root, "--config", extra])[0], 0)

    def test_no_user_config(self):
        root = self.path("proj")
        self.write("proj/CLAUDE.md", lines(120))
        self.write_json("user-config.json", {"budget": {"rules": {"claude-md": {"max_lines": 100}}}})
        self.assertEqual(self.run_script("budget.py", ["--root", root])[0], 1)
        self.assertEqual(self.run_script("budget.py", ["--root", root, "--no-user-config"])[0], 0)

    def test_file_cap_makes_the_check_fail_loudly(self):
        root = self.path("proj")
        for i in range(5):
            self.write("proj/a{}.txt".format(i), "x\n")
        self.write("proj/z/CLAUDE.md", lines(300))
        cut = self.write_json("cut.json", {"budget": {"max_files": 3}})
        code, out, err = self.run_script("budget.py", ["--root", root, "--config", cut])
        self.assertEqual(code, 2)  # nothing found over, but not everything was looked at
        self.assertIn("0 over budget (incomplete)", out)
        self.assertIn("budget.max_files", err)
        code, out, _ = self.run_script("budget.py", ["--root", root, "--config", cut, "--json"])
        self.assertEqual(code, 2)
        data = json.loads(out)
        self.assertTrue(data["truncated"])
        self.assertEqual(data["max_files"], 3)
        # a file over budget inside the cap still exits 1, with the warning
        self.write("proj/CLAUDE.md", lines(300))
        code, out, err = self.run_script("budget.py", ["--root", root, "--config", cut])
        self.assertEqual(code, 1)
        self.assertIn("budget.max_files", err)
        # complete check: no warning, truncated false
        code, out, err = self.run_script("budget.py", ["--root", root, "--json"])
        self.assertEqual((code, err), (1, ""))
        self.assertFalse(json.loads(out)["truncated"])

    def test_no_user_config_outside_git_under_home(self):
        # HOME is self.tmp in run_script. A folder under HOME that is not a git
        # repository must not pick up ~/.claude/long-session.json as its project file.
        self.write_json(".claude/long-session.json", {"budget": {"rules": {"claude-md": {"max_lines": 5}}}})
        self.write("work/sub/CLAUDE.md", lines(30))
        root = self.path("work", "sub")
        os.environ.pop("LONG_SESSION_USER_CONFIG")  # use the default user file location
        self.assertEqual(self.run_script("budget.py", ["--root", root])[0], 1)  # user file applies
        self.assertEqual(self.run_script("budget.py", ["--root", root, "--no-user-config"])[0], 0)

    def test_project_dir_checks_the_repo_root(self):
        self.make_repo()
        self.write("repo/CLAUDE.md", lines(250))
        self.write("repo/sub/notes.md", "x\n")
        sub = self.path("repo", "sub")
        code, out, _ = self.run_script("budget.py", ["--project-dir", sub])
        self.assertEqual(code, 1, out)
        self.assertIn("OVER CLAUDE.md: lines 250 > 200", out)
        # --root is used as given: only the subfolder is checked
        code, out, _ = self.run_script("budget.py", ["--root", sub])
        self.assertEqual(code, 0, out)
        self.assertIn("0 file(s) checked", out)

    def test_usage_errors(self):
        self.assertEqual(self.run_script("budget.py", ["--root", self.path("missing")])[0], 2)
        self.assertEqual(self.run_script("budget.py", ["--bogus"])[0], 2)


if __name__ == "__main__":
    unittest.main()
