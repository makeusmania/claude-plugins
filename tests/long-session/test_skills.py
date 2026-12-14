import os
import re
import unittest

from helpers import PLUGIN

SKILLS = {"handoff": "handoff_info.py", "budget": "budget.py"}


def frontmatter(name):
    with open(os.path.join(PLUGIN, "skills", name, "SKILL.md"), encoding="utf-8") as f:
        text = f.read()
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields, text[match.end():]


class SkillFilesTest(unittest.TestCase):
    def test_skills_pre_approve_nothing(self):
        # The plugin directory refuses skills that pre-approve shell commands, so
        # the user approves the helper script like any other command.
        for name in SKILLS:
            fields, _ = frontmatter(name)
            self.assertNotIn("allowed-tools", fields, name)
            self.assertNotIn("allowedTools", fields, name)
            self.assertTrue(fields["description"], name)

    def test_body_runs_the_script_that_is_allowed(self):
        for name, script in SKILLS.items():
            _, body = frontmatter(name)
            self.assertIn('python3 "${CLAUDE_PLUGIN_ROOT}/scripts/' + script + '"', body, name)
            self.assertIn("on its own", body, name)

    def test_skills_pass_the_project_dir(self):
        # --project-dir lets the script use the repository root when the session
        # started in a subfolder.
        for name in SKILLS:
            _, body = frontmatter(name)
            self.assertIn('--project-dir "${CLAUDE_PROJECT_DIR}"', body, name)
            self.assertNotIn("--root", body, name)

    def test_handoff_follows_the_user_language_but_keeps_the_section_heading(self):
        _, body = frontmatter("handoff")
        flat = " ".join(body.split())
        self.assertIn("Write in the language the user writes in", flat)
        self.assertIn("keep its heading exactly as configured (`handoff.heading`, default `## Handoff`)", flat)

    def test_scripts_exist(self):
        for script in SKILLS.values():
            self.assertTrue(os.path.isfile(os.path.join(PLUGIN, "scripts", script)), script)


if __name__ == "__main__":
    unittest.main()
