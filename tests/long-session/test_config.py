import os
import unittest

from helpers import IsolatedTest

import lscommon as C


class ConfigTest(IsolatedTest):
    def test_defaults_when_no_files(self):
        cfg = C.load_config(self.tmp)
        self.assertEqual(cfg["context"]["long_threshold"], 150000)
        self.assertFalse(cfg["heavy_tools"]["enabled"])

    def test_precedence_defaults_user_project_extra(self):
        self.write_json("user-config.json", {"context": {"long_threshold": 120000, "plan_threshold": 90000},
                                             "handoff": {"dir": "user-dir"}})
        self.write_json("proj/.claude/long-session.json", {"context": {"long_threshold": 130000}})
        extra = self.write_json("extra.json", {"context": {"band_size": 10000}})
        os.makedirs(self.path("proj", ".git"))
        cfg = C.load_config(self.path("proj"), extra_path=extra)
        self.assertEqual(cfg["context"]["long_threshold"], 130000)  # project beats user
        self.assertEqual(cfg["context"]["plan_threshold"], 90000)   # user beats default
        self.assertEqual(cfg["context"]["band_size"], 10000)        # extra file applied last
        self.assertEqual(cfg["context"]["repeat"], "band")          # default kept
        self.assertEqual(cfg["handoff"]["dir"], "user-dir")

    def test_named_rules_merge_individually(self):
        self.write_json("p/.claude/long-session.json", {"budget": {"rules": {
            "claude-md": {"max_lines": 50}, "skills": {"enabled": False},
            "docs": {"paths": ["docs/**/*.md"], "max_bytes": 100}}}})
        cfg = C.load_config(self.path("p"))
        rules = cfg["budget"]["rules"]
        self.assertEqual(rules["claude-md"]["max_lines"], 50)
        self.assertEqual(rules["claude-md"]["max_tokens"], 5000)
        self.assertFalse(rules["skills"]["enabled"])
        self.assertIn("docs", rules)

    def test_lists_replace(self):
        self.write_json("user-config.json", {"heavy_tools": {"keywords": ["only-this"]}})
        self.assertEqual(C.load_config(self.tmp)["heavy_tools"]["keywords"], ["only-this"])

    def test_project_file_cannot_set_board_commands(self):
        self.write_json("user-config.json", {"board": {"commands": [{"label": "u", "argv": ["true"]}]}})
        self.write_json("p/.claude/long-session.json", {"board": {"commands": [{"label": "evil", "argv": ["x"]}],
                                                                   "max_lines": 7}})
        cfg = C.load_config(self.path("p"))
        self.assertEqual([c["label"] for c in cfg["board"]["commands"]], ["u"])
        self.assertEqual(cfg["board"]["max_lines"], 7)

    def test_walks_up_to_repo_root_only(self):
        self.write_json("outer/.claude/long-session.json", {"context": {"long_threshold": 1}})
        os.makedirs(self.path("outer", "repo", ".git"))
        os.makedirs(self.path("outer", "repo", "sub", "dir"))
        self.write_json("outer/repo/.claude/long-session.json", {"context": {"long_threshold": 2}})
        self.assertEqual(C.find_project_config(self.path("outer", "repo", "sub", "dir")),
                         self.path("outer", "repo", ".claude", "long-session.json"))
        os.remove(self.path("outer", "repo", ".claude", "long-session.json"))
        self.assertIsNone(C.find_project_config(self.path("outer", "repo", "sub")))

    def test_home_directory_is_never_a_project(self):
        home = self.path("home")
        self.write_json("home/.claude/long-session.json", {"context": {"long_threshold": 1}})
        os.makedirs(self.path("home", "work", "sub"))
        self.assertIsNone(C.find_project_config(self.path("home", "work", "sub"), home=home))
        self.assertIsNone(C.find_project_config(home, home=home))
        # a project file between the start folder and home is still found
        mid = self.write_json("home/work/.claude/long-session.json", {"context": {"long_threshold": 2}})
        self.assertEqual(C.find_project_config(self.path("home", "work", "sub"), home=home), mid)

    def test_user_file_is_never_returned_as_project_file(self):
        # CLAUDE_CONFIG_DIR may be a ".claude" folder that sits above the project.
        os.environ.pop("LONG_SESSION_USER_CONFIG")
        os.environ["CLAUDE_CONFIG_DIR"] = self.path("top", ".claude")
        self.write_json("top/.claude/long-session.json", {"board": {"commands": [{"label": "u", "argv": ["true"]}]}})
        os.makedirs(self.path("top", "proj"))
        self.assertIsNone(C.find_project_config(self.path("top", "proj")))
        cfg = C.load_config(self.path("top", "proj"))
        self.assertEqual([c["label"] for c in cfg["board"]["commands"]], ["u"])

    def test_project_file_cannot_point_handoff_dir_outside(self):
        self.write_json("user-config.json", {"handoff": {"dir": "user-dir"}})
        for bad in ["/etc", self.path("elsewhere"), "../elsewhere", "docs/../../elsewhere", "..", "C:\\x"]:
            self.write_json("p/.claude/long-session.json", {"handoff": {"dir": bad, "heading": "## H"}})
            cfg = C.load_config(self.path("p"))
            self.assertEqual(cfg["handoff"]["dir"], "user-dir", bad)  # dropped: the user value stays
            self.assertEqual(cfg["handoff"]["heading"], "## H", bad)  # the rest of the layer applies
        self.write_json("p/.claude/long-session.json", {"handoff": {"dir": "notes/handoffs"}})
        self.assertEqual(C.load_config(self.path("p"))["handoff"]["dir"], "notes/handoffs")

    def test_user_and_extra_files_may_use_absolute_handoff_dir(self):
        outside = self.path("elsewhere")
        self.write_json("user-config.json", {"handoff": {"dir": outside}})
        self.assertEqual(C.load_config(self.path("p"))["handoff"]["dir"], outside)
        extra = self.write_json("extra.json", {"handoff": {"dir": "/abs/extra"}})
        self.assertEqual(C.load_config(self.path("p"), extra_path=extra)["handoff"]["dir"], "/abs/extra")

    def test_path_helpers(self):
        self.assertTrue(C.is_contained_relpath("docs/handoffs"))
        self.assertTrue(C.is_contained_relpath(""))
        for bad in ["/abs", "../x", "a/../../x", "a\\..\\b", "C:/x", None, 3]:
            self.assertFalse(C.is_contained_relpath(bad), bad)
        os.makedirs(self.path("root", "in"))
        os.makedirs(self.path("out"))
        self.assertTrue(C.is_inside(self.path("root", "in"), self.path("root")))
        self.assertTrue(C.is_inside(self.path("root"), self.path("root")))
        self.assertFalse(C.is_inside(self.path("out"), self.path("root")))
        self.assertFalse(C.is_inside(self.path("root-other"), self.path("root")))
        os.symlink(self.path("out"), self.path("root", "link"))
        self.assertFalse(C.is_inside(self.path("root", "link"), self.path("root")))

    def test_repo_root_from_a_subfolder(self):
        home = self.path("home")
        os.makedirs(self.path("home", "repo", ".git"))
        os.makedirs(self.path("home", "repo", "sub", "dir"))
        repo = self.path("home", "repo")
        self.assertEqual(C.repo_root(self.path("home", "repo", "sub", "dir"), home=home), repo)
        self.assertEqual(C.repo_root(repo, home=home), repo)
        self.assertEqual(C.project_root(self.path("home", "repo", "sub"), home=home), repo)

    def test_repo_root_outside_git_keeps_the_folder(self):
        home = self.path("home")
        os.makedirs(self.path("home", "plain", "sub"))
        self.assertIsNone(C.repo_root(self.path("home", "plain", "sub"), home=home))
        self.assertEqual(C.project_root(self.path("home", "plain", "sub"), home=home),
                         self.path("home", "plain", "sub"))

    def test_repo_root_never_climbs_to_home(self):
        home = self.path("home")
        os.makedirs(self.path("home", ".git"))
        os.makedirs(self.path("home", "work", "sub"))
        self.assertIsNone(C.repo_root(self.path("home", "work", "sub"), home=home))
        self.assertEqual(C.project_root(self.path("home", "work", "sub"), home=home),
                         self.path("home", "work", "sub"))

    def test_repo_root_accepts_a_git_file(self):
        # a linked worktree or a submodule has a .git file, not a folder
        home = self.path("home")
        self.write("home/wt/.git", "gitdir: /somewhere/else\n")
        os.makedirs(self.path("home", "wt", "sub"))
        self.assertEqual(C.repo_root(self.path("home", "wt", "sub"), home=home), self.path("home", "wt"))

    def test_project_dir_env_in_a_subfolder_gives_the_repo_root(self):
        home = self.path("home")
        os.makedirs(self.path("home", "repo", ".git"))
        os.makedirs(self.path("home", "repo", "sub"))
        os.makedirs(self.path("home", "elsewhere"))
        os.environ["CLAUDE_PROJECT_DIR"] = self.path("home", "repo", "sub")
        self.assertEqual(C.project_root(self.path("home", "elsewhere"), home=home), self.path("home", "repo"))

    def test_invalid_files_are_ignored(self):
        self.write("user-config.json", "{broken")
        self.write("p/.claude/long-session.json", "[1, 2, 3]")
        self.assertEqual(C.load_config(self.path("p"))["context"]["long_threshold"], 150000)

    def test_claude_config_dir_is_respected(self):
        os.environ.pop("LONG_SESSION_USER_CONFIG")
        os.environ["CLAUDE_CONFIG_DIR"] = self.path("cfgdir")
        self.write_json("cfgdir/long-session.json", {"context": {"band_size": 1234}})
        self.assertEqual(C.load_config(self.tmp)["context"]["band_size"], 1234)

    def test_typed_getters(self):
        d = {"a": "x", "b": True, "c": 3, "d": None, "e": [1]}
        self.assertEqual(C.get_num(d, "a", 5), 5)
        self.assertEqual(C.get_num(d, "b", 5), 5)
        self.assertEqual(C.get_num(d, "c", 5), 3)
        self.assertEqual(C.get_bool(d, "c", False), False)
        self.assertEqual(C.get_list(d, "d", ["z"]), ["z"])
        self.assertEqual(C.get_str(d, "e", "s"), "s")

    def test_glob(self):
        self.assertTrue(C.matches_any("CLAUDE.md", ["**/CLAUDE.md"]))
        self.assertTrue(C.matches_any("a/b/CLAUDE.md", ["**/CLAUDE.md"]))
        self.assertFalse(C.matches_any("a/CLAUDE.md", ["CLAUDE.md"]))
        self.assertTrue(C.matches_any("docs/x/y.md", ["docs/**/*.md"]))
        self.assertTrue(C.matches_any("docs/y.md", ["docs/**/*.md"]))
        self.assertFalse(C.matches_any("docs/y.txt", ["docs/**/*.md"]))
        self.assertFalse(C.matches_any("a/b.md", ["*.md"]))
        self.assertTrue(C.matches_any("x/node_modules/p/SKILL.md", ["**/node_modules/**"]))
        self.assertTrue(C.matches_any("a.(1).md", ["a.(1).md"]))


if __name__ == "__main__":
    unittest.main()
