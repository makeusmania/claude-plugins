"""The manifest, icon and hooks meet the rules the plugin directory checks."""
import json
import os
import re
import struct
import unittest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "plugins", "long-session")


def load(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return json.load(f)


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.manifest = load(".claude-plugin", "plugin.json")

    def test_listing_fields_are_set(self):
        m = self.manifest
        self.assertRegex(m["name"], r"^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$")
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")
        self.assertTrue(m["description"].strip())
        self.assertTrue(m["author"]["name"].strip())
        self.assertEqual(m["license"], "MIT")
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "LICENSE")))
        for key in ("homepage", "repository", "documentationUrl", "supportUrl", "privacyPolicyUrl"):
            self.assertTrue(m[key].startswith("https://"), key)

    def test_no_fields_the_directory_refuses(self):
        allowed = {"name", "displayName", "version", "description", "author", "homepage",
                   "repository", "documentationUrl", "supportUrl", "privacyPolicyUrl",
                   "license", "icon", "keywords"}
        self.assertEqual(set(self.manifest) - allowed, set())

    def test_icon_is_a_square_png_of_an_accepted_size(self):
        rel = self.manifest["icon"]
        self.assertFalse(os.path.isabs(rel))
        self.assertNotIn("..", rel.split("/"))
        path = os.path.join(ROOT, rel)
        self.assertLess(os.path.getsize(path), 2 * 1024 * 1024)
        with open(path, "rb") as f:
            head = f.read(24)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", head[16:24])
        self.assertEqual(width, height)
        self.assertTrue(512 <= width <= 2048, width)

    def test_readme_is_long_enough_and_has_the_disclosure_sections(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            text = f.read()
        prose = re.sub(r"```.*?```", "", text, flags=re.S)
        self.assertGreater(len(prose.split()), 40)
        for heading in ("## Examples", "## What runs on your machine", "## Privacy",
                        "## Troubleshooting", "## Support and security"):
            self.assertIn(heading, text)

    def test_hook_commands_only_use_the_plugin_root(self):
        hooks = load("hooks", "hooks.json")["hooks"]
        commands = [h["command"] for groups in hooks.values() for g in groups for h in g["hooks"]]
        self.assertEqual(len(commands), 3)
        for command in commands:
            rest = command.replace("${CLAUDE_PLUGIN_ROOT}", "")
            for forbidden in ("$", "`", "*", "..", " -c "):
                self.assertNotIn(forbidden, rest, command)
            script = re.search(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^"\s]+)', command).group(1)
            self.assertTrue(os.path.isfile(os.path.join(ROOT, script)), script)


if __name__ == "__main__":
    unittest.main()
