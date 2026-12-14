import json
import os
import time
import unittest

from helpers import IsolatedTest

import board as BD
import lscommon as C


class ParseStatusTest(unittest.TestCase):
    def test_parse_porcelain_v2(self):
        text = "\n".join([
            "# branch.oid abc",
            "# branch.head feature/x",
            "# branch.upstream origin/feature/x",
            "# branch.ab +2 -1",
            "1 M. N... 100644 100644 100644 a b staged.txt",
            "1 .M N... 100644 100644 100644 a b modified.txt",
            "1 MM N... 100644 100644 100644 a b both.txt",
            "2 R. N... 100644 100644 100644 a b R100 new.txt\told.txt",
            "u UU N... 1 2 3 4 a b c conflict.txt",
            "? untracked.txt",
            "? other.txt",
        ])
        s = BD.parse_status_v2(text)
        self.assertEqual(s["branch"], "feature/x")
        self.assertEqual(s["upstream"], "origin/feature/x")
        self.assertEqual((s["ahead"], s["behind"]), (2, 1))
        self.assertEqual((s["staged"], s["modified"], s["untracked"], s["conflicts"]), (3, 2, 2, 1))


class BoardTest(IsolatedTest):
    def cfg(self, override=None):
        return C.deep_merge(C.DEFAULTS, override or {})

    def repo_with_commit(self):
        root = self.make_repo()
        self.write("repo/README.md", "hello\n")
        self.git(root, "add", "README.md")
        self.git(root, "commit", "-q", "-m", "first commit")
        return root

    def test_git_section(self):
        root = self.repo_with_commit()
        self.write("repo/new.txt", "x")
        self.write("repo/README.md", "changed\n")
        lines = BD.git_lines(root, 2.0)
        self.assertIn("git: main (no upstream; 1 commit(s) not on any remote)", lines[0])
        self.assertIn("staged 0, modified 1, untracked 1", lines[0])
        self.assertIn("first commit", lines[1])

    def test_not_a_repo_has_no_git_section(self):
        os.makedirs(self.path("plain"))
        self.assertEqual(BD.git_lines(self.path("plain"), 2.0), [])

    def test_handoffs_newest_first_and_extra_globs(self):
        root = self.repo_with_commit()
        old = self.write("repo/docs/handoffs/2020-01-01-old.md", "# Handoff: old\n")
        self.write("repo/docs/handoffs/2020-02-01-new.md", "# Handoff: new topic\n")
        self.write("repo/docs/handoffs/notes.txt", "not markdown")
        self.write("repo/docs/plans/plan-a.md", "# Plan A\n\n## Handoff\n- step\n")
        self.write("repo/docs/plans/plan-b.md", "# Plan B\nno section\n")
        past = time.time() - 5 * 86400
        os.utime(old, (past, past))
        cfg = self.cfg({"handoff": {"extra_globs": ["docs/plans/*.md"]}})
        rows = BD.find_handoffs(root, cfg)
        names = [r[0] for r in rows]
        self.assertEqual(set(names), {"docs/handoffs/2020-01-01-old.md", "docs/handoffs/2020-02-01-new.md",
                                      "docs/plans/plan-a.md"})
        self.assertEqual(names[-1], "docs/handoffs/2020-01-01-old.md")
        out = BD.handoff_lines(root, cfg, 2, 2.0)
        self.assertEqual(out[0], "handoffs (3 found, newest first):")
        self.assertEqual(len(out), 3)

    def test_handoffs_never_come_from_outside_the_project(self):
        root = self.repo_with_commit()
        self.write("outside/secret.md", "# Private title\n")
        self.write("repo/docs/handoffs/real.md", "# Handoff: real\n")
        # a symlinked file inside the handoff dir, and one matched by extra_globs
        os.symlink(self.path("outside", "secret.md"), self.path("repo", "docs", "handoffs", "link.md"))
        self.write("outside/plan.md", "# Plan\n\n## Handoff\n")
        os.makedirs(self.path("repo", "docs", "plans"))
        os.symlink(self.path("outside", "plan.md"), self.path("repo", "docs", "plans", "plan.md"))
        cfg = self.cfg({"handoff": {"extra_globs": ["docs/plans/*.md"]}})
        self.assertEqual([r[0] for r in BD.find_handoffs(root, cfg)], ["docs/handoffs/real.md"])
        # a relative dir that leaves the project, by ".." or through a symlinked folder
        os.symlink(self.path("outside"), self.path("repo", "linked"))
        for rel in ["../outside", "linked"]:
            self.assertEqual(BD.find_handoffs(root, self.cfg({"handoff": {"dir": rel}})), [], rel)
        # an absolute dir is allowed: only the user's own config can set one
        rows = BD.find_handoffs(root, self.cfg({"handoff": {"dir": self.path("outside")}}))
        self.assertEqual(sorted(r[2] for r in rows), ["Plan", "Private title"])

    def test_project_config_cannot_list_another_folder(self):
        root = self.repo_with_commit()
        self.write("outside/secret.md", "# Private title\n")
        self.write_json("repo/.claude/long-session.json", {"handoff": {"dir": self.path("outside")}})
        code, out, _ = self.run_script("board.py", ["--print", "--root", root])
        self.assertEqual(code, 0)
        self.assertNotIn("secret.md", out)
        self.assertNotIn("Private title", out)

    def test_budget_section(self):
        root = self.repo_with_commit()
        self.write("repo/CLAUDE.md", "x\n" * 300)
        out = BD.budget_lines(root, self.cfg(), 5, 2.0)
        self.assertEqual(out[0], "over size budget (1):")
        self.assertIn("CLAUDE.md: lines 300 > 200", out[1])

    def test_budget_section_says_when_the_file_list_was_cut(self):
        root = self.repo_with_commit()
        for i in range(5):
            self.write("repo/a{}.txt".format(i), "x\n")
        self.write("repo/z/CLAUDE.md", "x\n" * 300)
        out = BD.budget_lines(root, self.cfg({"budget": {"max_files": 3}}), 5, 2.0)
        self.assertEqual(len(out), 1)
        self.assertIn("file list cut at 3 files (budget.max_files)", out[0])

    def test_git_calls_do_not_take_optional_locks(self):
        seen = []
        real_run = C.subprocess.run

        def fake_run(argv, **kwargs):
            seen.append(list(argv))
            return real_run(argv, **kwargs)

        C.subprocess.run = fake_run
        try:
            root = self.repo_with_commit()
            del seen[:]
            BD.build_board(root, self.cfg())
        finally:
            C.subprocess.run = real_run
        git_calls = [a for a in seen if a and a[0] == "git"]
        self.assertTrue(git_calls)
        for argv in git_calls:
            self.assertEqual(argv[1], "--no-optional-locks", argv)

    def test_line_cap(self):
        root = self.repo_with_commit()
        for i in range(30):
            self.write("repo/pkg{}/CLAUDE.md".format(i), "x\n" * 300)
        for i in range(10):
            self.write("repo/docs/handoffs/h{}.md".format(i), "# h{}\n".format(i))
        cfg = self.cfg({"board": {"max_lines": 8, "max_handoffs": 10, "max_budget_lines": 30}})
        lines = BD.build_board(root, cfg)
        self.assertEqual(len(lines), 8)
        self.assertTrue(lines[-1].startswith("... ("))

    def test_sections_can_be_disabled(self):
        root = self.repo_with_commit()
        self.write("repo/CLAUDE.md", "x\n" * 300)
        cfg = self.cfg({"board": {"sections": {"git": False, "handoffs": False, "budget": False}}})
        self.assertEqual(BD.build_board(root, cfg), [])

    def test_user_commands(self):
        root = self.repo_with_commit()
        cfg = self.cfg({"board": {"sections": {"git": False}, "commands": [
            {"label": "echo", "argv": ["sh", "-c", "echo one; echo two"], "max_lines": 1},
            {"label": "slow", "argv": ["sh", "-c", "sleep 5"], "timeout": 0.2},
            {"label": "missing", "argv": ["definitely-not-a-real-binary-xyz"]},
            {"label": "bad", "argv": "not a list"},
        ]}})
        out = BD.command_lines(root, cfg)
        self.assertEqual(out, ["echo: one", "slow: (timed out)", "missing: (could not run)"])


class BoardHookTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.root = self.make_repo()
        self.write("repo/CLAUDE.md", "x\n" * 250)

    def run_hook(self, **fields):
        data = {"session_id": "s", "transcript_path": self.path("t.jsonl"), "cwd": self.root,
                "hook_event_name": "SessionStart", "source": "startup"}
        data.update(fields)
        return self.run_script("board.py", [], json.dumps(data))

    def test_session_start_json(self):
        code, out, err = self.run_hook()
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        hso = payload["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "SessionStart")
        self.assertIn("git: main", hso["additionalContext"])
        self.assertIn("CLAUDE.md: lines 250 > 200", hso["additionalContext"])
        self.assertNotIn("systemMessage", payload)
        self.assertLessEqual(len(hso["additionalContext"].splitlines()), 20)

    def test_show_to_user_and_source_filter(self):
        self.write_json("repo/.claude/long-session.json", {"board": {"show_to_user": True, "sources": ["startup"]}})
        payload = json.loads(self.run_hook()[1])
        self.assertEqual(payload["systemMessage"], payload["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.run_hook(source="compact")[:2], (0, ""))

    def test_project_dir_env_wins_over_cwd(self):
        os.makedirs(self.path("elsewhere"))
        code, out, _ = self.run_script("board.py", [], json.dumps({"cwd": self.path("elsewhere"), "source": "startup"}),
                                       env_extra={"CLAUDE_PROJECT_DIR": self.root})
        self.assertIn("CLAUDE.md", out)

    def test_disabled_and_subagent(self):
        self.assertEqual(self.run_hook(agent_id="x")[:2], (0, ""))
        self.write_json("repo/.claude/long-session.json", {"board": {"enabled": False}})
        self.assertEqual(self.run_hook()[:2], (0, ""))

    def test_broken_input_is_silent(self):
        for stdin in ["", "nope", "3", b"\xff\x00"]:
            self.assertEqual(self.run_script("board.py", [], stdin), (0, "", ""))
        self.assertEqual(self.run_hook(cwd=12345)[0], 0)

    def test_print_mode(self):
        code, out, _ = self.run_script("board.py", ["--print", "--root", self.root])
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("[long-session] Session board"))


class SubfolderTest(IsolatedTest):
    """A session started in a subfolder of a repository uses the repository root."""

    def setUp(self):
        super().setUp()
        self.root = self.make_repo()
        self.write("repo/CLAUDE.md", "x\n" * 250)
        self.write("repo/docs/handoffs/2020-01-01-topic.md", "# Handoff: topic\n")
        self.sub = self.path("repo", "sub")
        os.makedirs(self.sub)

    def assert_root_board(self, out):
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("CLAUDE.md: lines 250 > 200", context)
        self.assertIn("docs/handoffs/2020-01-01-topic.md", context)
        self.assertNotIn("..", context)

    def test_hook_cwd_in_a_subfolder(self):
        code, out, err = self.run_script("board.py", [], json.dumps({"cwd": self.sub, "source": "startup"}))
        self.assertEqual(code, 0, err)
        self.assert_root_board(out)

    def test_project_dir_env_in_a_subfolder(self):
        os.makedirs(self.path("elsewhere"))
        code, out, err = self.run_script("board.py", [], json.dumps({"cwd": self.path("elsewhere"), "source": "startup"}),
                                         env_extra={"CLAUDE_PROJECT_DIR": self.sub})
        self.assertEqual(code, 0, err)
        self.assert_root_board(out)

    def test_handoff_info_project_dir(self):
        code, out, _ = self.run_script("handoff_info.py", ["--project-dir", self.sub])
        self.assertEqual(code, 0)
        self.assertIn("project root: " + self.root + "\n", out)
        self.assertIn("docs/handoffs/2020-01-01-topic.md", out)
        # --root is used as given
        code, out, _ = self.run_script("handoff_info.py", ["--root", self.sub])
        self.assertIn("project root: " + self.sub + "\n", out)


class QuietBoardTest(IsolatedTest):
    """With board.quiet (the default) a clean, pushed repository adds nothing."""

    def setUp(self):
        super().setUp()
        self.root = self.make_repo()
        remote = self.path("remote.git")
        self.git(self.tmp, "init", "-q", "--bare", remote)
        self.write("repo/README.md", "hello\n")
        self.git(self.root, "add", "README.md")
        self.git(self.root, "commit", "-q", "-m", "first commit")
        self.git(self.root, "remote", "add", "origin", remote)
        self.git(self.root, "push", "-q", "-u", "origin", "main")

    def run_hook(self):
        return self.run_script("board.py", [], json.dumps({"cwd": self.root, "source": "startup"}))

    def test_quiet_until_there_is_something_to_report(self):
        self.assertEqual(self.run_hook(), (0, "", ""))
        # an unpushed commit
        self.write("repo/a.txt", "a\n")
        self.git(self.root, "add", "a.txt")
        self.git(self.root, "commit", "-q", "-m", "second commit")
        code, out, _ = self.run_hook()
        self.assertIn("ahead 1", out)
        self.git(self.root, "push", "-q")
        self.assertEqual(self.run_hook(), (0, "", ""))
        # a handoff brings the whole board, git lines included
        handoff = self.write("repo/docs/handoffs/2020-01-01-topic.md", "# Handoff: topic\n")
        context = json.loads(self.run_hook()[1])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("docs/handoffs/2020-01-01-topic.md", context)
        self.assertIn("git: main -> origin/main (ahead 0, behind 0)", context)
        os.remove(handoff)
        self.assertEqual(self.run_hook(), (0, "", ""))
        # quiet can be turned off
        self.write_json("repo/.claude/long-session.json", {"board": {"quiet": False}})
        self.assertIn("git: main -> origin/main", self.run_hook()[1])

    def test_print_always_shows_the_board(self):
        code, out, _ = self.run_script("board.py", ["--print", "--root", self.root])
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("[long-session] Session board"))
        self.assertIn("git: main -> origin/main (ahead 0, behind 0)", out)

    def test_build_board_quiet_argument(self):
        cfg = C.deep_merge(C.DEFAULTS, {})
        self.assertEqual(BD.build_board(self.root, cfg), [])
        self.assertTrue(BD.build_board(self.root, cfg, quiet=False))
        lines, notable = BD.git_report(self.root, 2.0)
        self.assertFalse(notable)
        self.assertEqual(lines, BD.git_lines(self.root, 2.0))


class HandoffInfoTest(IsolatedTest):
    def test_info_output(self):
        root = self.make_repo()
        self.write("repo/a.txt", "a")
        self.git(root, "add", "a.txt")
        self.git(root, "commit", "-q", "-m", "add a")
        self.write("repo/docs/handoffs/2020-01-01-topic.md", "# Handoff: topic\n")
        code, out, _ = self.run_script("handoff_info.py", ["--root", root])
        self.assertEqual(code, 0)
        self.assertIn("handoff dir (config handoff.dir): docs/handoffs", out)
        self.assertIn("docs/handoffs/2020-01-01-topic.md", out)
        self.assertIn("add a", out)

    def test_outside_git(self):
        os.makedirs(self.path("plain"))
        code, out, _ = self.run_script("handoff_info.py", ["--root", self.path("plain")])
        self.assertEqual(code, 0)
        self.assertIn("existing handoffs: none", out)
        self.assertIn("git: not a repository", out)


if __name__ == "__main__":
    unittest.main()
