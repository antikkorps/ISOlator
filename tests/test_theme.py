import subprocess
import tempfile
import unittest
from pathlib import Path

from isolator.config import Theme
from isolator.icons import TAGS
from isolator.theme import (BANNER, FONT_NAME, FONT_SRC, PALETTES, THEME_DIR, grub_setup,
                            missing_font, theme_files, theme_txt, write_theme)

GREEN, AMBER = Theme(), Theme(accent="amber")


class BannerTest(unittest.TestCase):
    def test_banner_fits_a_theme_txt_string(self):
        # theme.txt strings have no escape: a double quote would end the label.
        for line in BANNER:
            self.assertNotIn('"', line)
            self.assertTrue(line.isascii() and line.isprintable(), line)

    def test_no_printf_directive_in_labels(self):
        # GRUB formats every label text with printf; only __timeout__ may hold %d.
        for line in theme_txt(GREEN).splitlines():
            if "text = " in line and "__timeout__" not in line:
                self.assertNotIn("%", line.split("text = ", 1)[1], line)

    def test_banner_lines_have_one_width(self):
        self.assertEqual(len({len(line) for line in BANNER}), 1)


class ThemeTxtTest(unittest.TestCase):
    def test_one_label_per_banner_line(self):
        txt = theme_txt(GREEN)
        for line in BANNER:
            self.assertIn(f'text = "{line}"', txt)

    def test_colours_follow_the_accent(self):
        self.assertIn(PALETTES["green"].accent_hex, theme_txt(GREEN))
        self.assertIn(PALETTES["amber"].accent_hex, theme_txt(AMBER))
        self.assertNotIn(PALETTES["green"].accent_hex, theme_txt(AMBER))

    def test_menu_uses_generated_pixmaps_and_the_shipped_font(self):
        txt = theme_txt(GREEN)
        self.assertIn('selected_item_pixmap_style = "select_*.png"', txt)
        self.assertIn('menu_pixmap_style = "menu_*.png"', txt)
        self.assertIn(f'item_font = "{FONT_NAME}"', txt)

    def test_desktop_image_is_always_set(self):
        # GRUB 2.12 scales the desktop image on every draw, even when there
        # is none, and leaves "null src bitmap" pending; it surfaces when a
        # submenu runs. A one-pixel image of the background colour avoids it.
        self.assertIn('desktop-image: "background.png"', theme_txt(GREEN))

    def test_terminal_box_has_pixmaps(self):
        # GRUB draws this box while it runs commands (e.g. entering a
        # submenu); without images it fails with "null src bitmap".
        self.assertIn('terminal-box: "term_*.png"', theme_txt(GREEN))

    def test_countdown_label(self):
        self.assertIn('id = "__timeout__"', theme_txt(GREEN))


class FilesTest(unittest.TestCase):
    def test_every_referenced_pixmap_and_icon_is_generated(self):
        files = theme_files(GREEN, font=b"PFF2")
        for name in ["background.png", "select_c.png", "scroll_thumb_c.png", "scroll_frame_c.png"] + [
                f"{box}_{p}.png" for box in ("menu", "term")
                for p in ("nw", "n", "ne", "w", "c", "e", "sw", "s", "se")]:
            self.assertTrue(files[name].startswith(b"\x89PNG"), name)
        for css in TAGS:
            self.assertIn(f"icons/{css}.png", files)
        self.assertEqual(files["unifont.pf2"], b"PFF2")
        self.assertEqual(files["theme.txt"], theme_txt(GREEN).encode())

    @unittest.skipUnless(FONT_SRC.exists(), "grub-common not installed")
    def test_shipped_font_has_the_name_theme_txt_uses(self):
        self.assertIn(FONT_NAME.encode() + b"\0", FONT_SRC.read_bytes()[:200])

    def test_missing_font_is_reported_before_anything_is_written(self):
        self.assertIsNone(missing_font(None, Path("/nonexistent.pf2")))
        self.assertIn("grub-common", missing_font(GREEN, Path("/nonexistent.pf2")))

    def test_write_theme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "multiboot").mkdir()
            font = root / "font.pf2"
            font.write_bytes(b"PFF2")
            write_theme(root, GREEN, font_src=font)
            self.assertTrue((root / THEME_DIR / "icons" / "linux.png").is_file())
            self.assertEqual((root / THEME_DIR / "unifont.pf2").read_bytes(), b"PFF2")


class GrubSetupTest(unittest.TestCase):
    def test_no_theme_no_setup(self):
        self.assertEqual(grub_setup(None), "")

    def test_graphics_only_if_the_font_loads(self):
        setup = grub_setup(GREEN)
        self.assertIn(f"if loadfont ($isopart)/{THEME_DIR}/unifont.pf2; then", setup)
        self.assertIn(f"set theme=($isopart)/{THEME_DIR}/theme.txt", setup)
        # The theme only makes sense once the graphical terminal is up.
        self.assertIn("    if terminal_output gfxterm; then\n"
                      f"        set theme=($isopart)/{THEME_DIR}/theme.txt\n", setup)

    def test_submenus_keep_the_theme(self):
        # A submenu is a new context: only exported variables reach it.
        setup = grub_setup(GREEN)
        self.assertIn("export menu_color_normal menu_color_highlight\n", setup)
        self.assertIn("        export theme\n", setup)

    def test_preferred_mode_keeps_the_16px_font_readable(self):
        self.assertIn("set gfxmode=1024x768,auto", grub_setup(GREEN))

    def test_text_console_colours_follow_the_accent(self):
        # The UEFI text console has only 8 background colours.
        self.assertIn("menu_color_highlight=black/green", grub_setup(GREEN))
        self.assertIn("menu_color_highlight=black/brown", grub_setup(AMBER))

    def test_setup_passes_grub_script_check(self):
        with tempfile.NamedTemporaryFile("w", suffix=".cfg") as tmp:
            tmp.write(grub_setup(AMBER))
            tmp.flush()
            res = subprocess.run(["grub-script-check", tmp.name], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
