"""The manifest meets the rules the plugin directory checks, and the module's own tests pass."""
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLUGIN = os.path.join(REPO, "plugins", "finish-line")


def read(*parts):
    with open(os.path.join(PLUGIN, *parts), encoding="utf-8") as f:
        return f.read()


class FinishLineTest(unittest.TestCase):
    def test_listing_fields_are_set(self):
        m = json.loads(read(".claude-plugin", "plugin.json"))
        self.assertEqual((m["name"], m["license"]), ("finish-line", "MIT"))
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")
        self.assertTrue(os.path.isfile(os.path.join(PLUGIN, "LICENSE")))
        for key in ("homepage", "repository", "documentationUrl", "supportUrl", "privacyPolicyUrl"):
            self.assertTrue(m[key].startswith("https://"), key)
        for key, field in m["userConfig"].items():
            self.assertTrue(field["title"] and field["description"] and "default" in field, key)

    def test_icon_is_a_square_png_of_an_accepted_size(self):
        with open(os.path.join(PLUGIN, ".claude-plugin", "icon.png"), "rb") as f:
            head = f.read(24)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", head[16:24])
        self.assertEqual(width, height)
        self.assertTrue(512 <= width <= 2048, width)

    def test_readme_has_the_disclosure_sections(self):
        text = read("README.md")
        self.assertGreater(len(re.sub(r"```.*?```", "", text, flags=re.S).split()), 40)
        for heading in ("## Examples", "## What runs on your machine", "## Privacy",
                        "## Troubleshooting", "## Support and security"):
            self.assertIn(heading, text)

    def test_only_a_module_and_no_network_or_commands(self):
        hooks = json.loads(read("hooks", "hooks.json"))
        self.assertEqual(hooks["modules"], ["./finish-line.tsx"])
        self.assertNotIn("hooks", hooks)
        code = read("hooks", "finish-line.tsx") + read("hooks", "core.ts")
        for noun in ("$.http", "$.process", "$.fs", "$.env", "$.model."):
            self.assertNotIn(noun, code)

    @unittest.skipUnless(shutil.which("claude"), "needs the claude command")
    def test_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = os.path.join(tmp, "plugin")
            shutil.copytree(PLUGIN, copy)
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "finish-line.test.tsx"),
                        os.path.join(copy, "hooks"))
            res = subprocess.run(["claude", "plugin", "test", copy], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=120)
            self.assertEqual(res.returncode, 0, res.stdout.decode()[-3000:])


if __name__ == "__main__":
    unittest.main()
