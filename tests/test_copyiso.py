import tempfile
import unittest
from pathlib import Path

from isolator.copyiso import CopyError, copy_iso, plan_copy, safe_dir, safe_name


class SafeNameTest(unittest.TestCase):
    def test_clean_name_is_kept(self):
        self.assertEqual(safe_name("debian-13.2.0-amd64-netinst.iso"),
                         "debian-13.2.0-amd64-netinst.iso")

    def test_spaces_and_accents_are_replaced(self):
        self.assertEqual(safe_name("Ubuntu 26.04 édition.iso"), "Ubuntu-26.04-edition.iso")

    def test_other_characters_are_dropped(self):
        self.assertEqual(safe_name("a$b'c(1).iso"), "abc1.iso")

    def test_no_hidden_or_option_like_name(self):
        self.assertEqual(safe_name(".-x.iso"), "x.iso")

    def test_name_with_nothing_left_is_refused(self):
        with self.assertRaises(CopyError):
            safe_name("日本.iso")

    def test_non_iso_file_is_refused(self):
        # A dragged SHA256SUMS must not land on the disk as SHA256SUMS.iso.
        with self.assertRaisesRegex(CopyError, "not an .iso"):
            safe_name("SHA256SUMS.gpg")

    def test_extension_is_normalised(self):
        self.assertEqual(safe_name("Foo.ISO"), "Foo.iso")


class SafeDirTest(unittest.TestCase):
    def test_default_layout(self):
        self.assertEqual(safe_dir("/x86_64/outils/"), "x86_64/outils")

    def test_parent_directory_is_refused(self):
        with self.assertRaises(CopyError):
            safe_dir("x86_64/../..")

    def test_unsafe_characters_are_refused(self):
        with self.assertRaises(CopyError):
            safe_dir("my isos")

    def test_empty_means_the_top(self):
        self.assertEqual(safe_dir("/"), "")


class CopyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.src = base / "src" / "My Distro.iso"
        self.src.parent.mkdir()
        self.src.write_bytes(b"x" * 10_000)
        self.root = base / "MULTIBOOT"
        self.root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_names_the_destination(self):
        dest = plan_copy(self.src, self.root, "x86_64", free=10**9)
        self.assertEqual(dest, self.root / "x86_64" / "My-Distro.iso")

    def test_existing_file_is_never_overwritten(self):
        (self.root / "My-Distro.iso").write_bytes(b"old")
        with self.assertRaisesRegex(CopyError, "already"):
            plan_copy(self.src, self.root, "", free=10**9)

    def test_not_enough_space(self):
        with self.assertRaisesRegex(CopyError, "space"):
            plan_copy(self.src, self.root, "", free=10_000)

    def test_copy_reports_progress_and_leaves_no_part_file(self):
        dest = self.root / "x86_64" / "My-Distro.iso"
        seen = []
        copy_iso(self.src, dest, seen.append, chunk=4096)
        self.assertEqual(dest.read_bytes(), self.src.read_bytes())
        self.assertEqual(seen, [4096, 8192, 10_000])
        self.assertEqual([p.name for p in dest.parent.iterdir()], ["My-Distro.iso"])

    def test_stale_part_file_from_a_crash_is_replaced(self):
        dest = self.root / "My-Distro.iso"
        (self.root / "My-Distro.iso.part").write_bytes(b"half")
        copy_iso(self.src, dest, lambda done: None)
        self.assertEqual(dest.read_bytes(), self.src.read_bytes())

    def test_failed_copy_removes_the_part_file(self):
        dest = self.root / "My-Distro.iso"

        def boom(done):
            raise OSError("disk unplugged")
        with self.assertRaises(OSError):
            copy_iso(self.src, dest, boom, chunk=4096)
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
