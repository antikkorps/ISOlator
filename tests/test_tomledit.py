import tempfile
import unittest
from pathlib import Path

from isolator.config import ConfigError, Theme, parse_config
from isolator.tomledit import save_theme, set_theme

USER_FILE = """# my settings
[menu]
timeout = 5   # short

[theme]
name = "retro"  # keep me
accent = "green"

[[menu.submenu]]
title = "Tools"
match = ["/tools/*"]
"""


class SetThemeTest(unittest.TestCase):
    def test_empty_file_gets_a_section(self):
        self.assertEqual(parse_config(set_theme("", "amber")).theme, Theme(accent="amber"))

    def test_accent_is_replaced_and_the_rest_kept(self):
        out = set_theme(USER_FILE, "amber")
        self.assertEqual(out, USER_FILE.replace('accent = "green"', 'accent = "amber"'))

    def test_accent_is_added_to_a_section_without_one(self):
        text = '[theme]\nname = "retro"\n\n[menu]\ntimeout = 3\n'
        cfg = parse_config(set_theme(text, "amber"))
        self.assertEqual((cfg.theme.accent, cfg.timeout), ("amber", 3))

    def test_section_is_appended_after_the_menu(self):
        text = "[menu]\ntimeout = 3\n"
        out = set_theme(text, "green")
        self.assertTrue(out.startswith(text))
        self.assertEqual(parse_config(out).theme, Theme())

    def test_none_removes_the_section_only(self):
        cfg = parse_config(set_theme(USER_FILE, None))
        self.assertIsNone(cfg.theme)
        self.assertEqual((cfg.timeout, cfg.submenu[0].title), (5, "Tools"))

    def test_removal_keeps_the_comment_of_the_next_table(self):
        text = '[theme]\naccent = "green"\n\n# my menu\n[menu]\ntimeout = 3\n'
        self.assertEqual(set_theme(text, None), "\n# my menu\n[menu]\ntimeout = 3\n")

    def test_header_without_final_newline(self):
        self.assertEqual(parse_config(set_theme("[theme]", "amber")).theme.accent, "amber")

    def test_layout_it_cannot_edit_is_refused(self):
        # Dotted keys at the top level: a text edit would get it wrong.
        with self.assertRaises(ConfigError):
            set_theme('theme.accent = "green"\n', "amber")

    def test_invalid_file_is_refused(self):
        with self.assertRaises(ConfigError):
            set_theme("[menu]\nbogus = 1\n", "amber")


class SaveThemeTest(unittest.TestCase):
    def test_creates_and_updates_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "isolator.toml"
            save_theme(path, "amber")
            self.assertEqual(parse_config(path.read_text()).theme.accent, "amber")
            save_theme(path, None)
            self.assertIsNone(parse_config(path.read_text()).theme)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["isolator.toml"])


if __name__ == "__main__":
    unittest.main()
