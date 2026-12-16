import tempfile
import unittest
from pathlib import Path

from isolator.genmenu import MenuError, generate, report_lines


class GenerateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "multiboot").mkdir()
        self.menu = self.root / "multiboot" / "menu.cfg"

    def tearDown(self):
        self.tmp.cleanup()

    def test_partition_not_mounted(self):
        with self.assertRaisesRegex(MenuError, "mounted"):
            generate(self.root / "nowhere")

    def test_invalid_config_writes_nothing(self):
        (self.root / "multiboot" / "isolator.toml").write_text("[menu]\ntimout = 5\n")
        with self.assertRaisesRegex(MenuError, "timout"):
            generate(self.root)
        self.assertFalse(self.menu.exists())

    def test_writes_the_menu(self):
        out = generate(self.root)
        self.assertEqual(out.target, self.menu)
        self.assertEqual(self.menu.read_text(), out.menu)

    def test_dry_run_writes_nothing(self):
        out = generate(self.root, dry_run=True)
        self.assertIsNone(out.target)
        self.assertFalse(self.menu.exists())

    def test_rejected_menu_is_kept_apart_from_the_message(self):
        err = MenuError("rejected", menu="menuentry {")
        self.assertEqual((str(err), err.menu), ("rejected", "menuentry {"))

    def test_unreadable_iso_is_reported_as_skipped(self):
        (self.root / "junk.iso").write_bytes(b"not an iso")
        lines = report_lines(generate(self.root, dry_run=True))
        self.assertTrue(any(l.startswith("  skipped  /junk.iso") for l in lines))

    def test_missing_default_is_warned(self):
        (self.root / "multiboot" / "isolator.toml").write_text(
            '[menu]\ndefault = "/gone.iso"\n')
        out = generate(self.root, dry_run=True)
        self.assertIn("/gone.iso", out.warnings[0])


if __name__ == "__main__":
    unittest.main()
