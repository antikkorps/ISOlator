import tempfile
import unittest
from pathlib import Path

from isolator.addon import adopt_modules, only_device_nodes_failed
from isolator.casper import changed_files, find_initrd_root, kernel_version, safe_path, snapshot


def make(root: Path, rel: str, data: bytes = b"") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


class AddonPiecesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_finds_main_archive_among_early_ones(self):
        make(self.dir, "early/kernel/x86/microcode/GenuineIntel.bin")
        make(self.dir, "main/scripts/casper-helpers")
        self.assertEqual(find_initrd_root(self.dir), self.dir / "main")

    def test_finds_root_of_single_archive(self):
        make(self.dir, "scripts/casper-helpers")
        self.assertEqual(find_initrd_root(self.dir), self.dir)

    def test_finds_root_by_another_marker(self):
        make(self.dir, "early/x")
        make(self.dir, "main/usr/sbin/iso-scan")
        self.assertEqual(find_initrd_root(self.dir, "usr/sbin/iso-scan"), self.dir / "main")

    def test_unpack_tolerates_only_device_node_failures(self):
        # dracut initrds hold /dev nodes, which cpio cannot create unprivileged.
        nodes = ("cpio: dev/console: Cannot mknod: Operation not permitted\n"
                 "cpio: dev/null: Cannot mknod: Operation not permitted\nunmkinitramfs: cpio failed\n")
        self.assertTrue(only_device_nodes_failed(nodes))
        for other in ("", "unmkinitramfs: cpio failed\n",
                      "cpio: etc/x: Cannot open: Permission denied\nunmkinitramfs: cpio failed\n",
                      nodes.replace("unmkinitramfs: cpio failed", "cpio: premature end of archive")):
            self.assertFalse(only_device_nodes_failed(other))

    def test_no_casper_is_an_error(self):
        make(self.dir, "init")
        with self.assertRaises(FileNotFoundError):
            find_initrd_root(self.dir)

    def test_kernel_version_needs_exactly_one(self):
        make(self.dir, "usr/lib/modules/7.0.0-30-generic/modules.dep")
        self.assertEqual(kernel_version(self.dir), "7.0.0-30-generic")
        make(self.dir, "usr/lib/modules/6.1.0/modules.dep")
        with self.assertRaises(ValueError):
            kernel_version(self.dir)

    def test_kernel_version_refuses_option_like_names(self):
        make(self.dir, "usr/lib/modules/-o..evil/modules.dep")
        with self.assertRaises(ValueError):
            kernel_version(self.dir)

    def test_kernel_version_refuses_symlinked_dir(self):
        (self.dir / "usr/lib/modules").mkdir(parents=True)
        (self.dir / "usr/lib/modules/6.8.0").symlink_to(Path.home())
        with self.assertRaises(ValueError):
            kernel_version(self.dir)

    def test_safe_path_refuses_symlinks_anywhere(self):
        make(self.dir, "real/file", b"x")
        (self.dir / "link").symlink_to(self.dir / "real")
        (self.dir / "real/out").symlink_to("/etc/passwd")
        self.assertEqual(safe_path(self.dir, "real/file"), self.dir / "real/file")
        for rel in ("link/file", "real/out", "../x"):
            with self.assertRaises(ValueError):
                safe_path(self.dir, rel)

    def test_changed_files_reports_new_and_modified_only(self):
        mods = self.dir / "usr/lib/modules/1"
        make(mods, "modules.dep", b"old")
        make(mods, "modules.builtin", b"same")
        before = snapshot(mods)
        make(mods, "modules.dep", b"new")
        make(mods, "modules.alias.bin", b"bin")
        self.assertEqual(changed_files(mods, before), ["modules.alias.bin", "modules.dep"])

    def test_builtin_indexes_are_never_shipped(self):
        # An initrd without modules.builtin (mkinitcpio) makes depmod write
        # empty modules.builtin*.bin; shipping them would hide built-in modules.
        mods = self.dir / "usr/lib/modules/1"
        make(mods, "modules.builtin.bin", b"full")
        make(mods, "modules.builtin.alias.bin", b"full")
        before = snapshot(mods)
        make(mods, "modules.builtin.bin")
        make(mods, "modules.builtin.alias.bin")
        make(mods, "modules.dep.bin", b"new")
        self.assertEqual(changed_files(mods, before), ["modules.dep.bin"])

    def test_adopts_modules_kept_in_another_archive(self):
        # mkinitcpio: modules in an uncompressed first archive, indexes in the main one.
        make(self.dir, "early/usr/lib/modules/7.1/kernel/fs/x.ko.zst", b"X")
        make(self.dir, "main/usr/lib/modules/7.1/modules.dep.bin")
        adopt_modules(self.dir, self.dir / "main", "7.1")
        self.assertEqual((self.dir / "main/usr/lib/modules/7.1/kernel/fs/x.ko.zst").read_bytes(), b"X")

    def test_adopting_leaves_an_initrd_with_its_own_modules_alone(self):
        make(self.dir, "early/usr/lib/modules/7.1/kernel/a.ko", b"EARLY")
        make(self.dir, "main/usr/lib/modules/7.1/kernel/a.ko", b"MAIN")
        adopt_modules(self.dir, self.dir / "main", "7.1")
        self.assertEqual((self.dir / "main/usr/lib/modules/7.1/kernel/a.ko").read_bytes(), b"MAIN")

    def test_adopting_never_follows_a_link_out_of_the_unpacked_tree(self):
        outside = Path(self.tmp.name + "-outside")
        make(outside, "usr/lib/modules/7.1/kernel/host.ko", b"HOST")
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        make(self.dir, "main/usr/lib/modules/7.1/modules.dep.bin")
        (self.dir / "early").symlink_to(outside)
        adopt_modules(self.dir, self.dir / "main", "7.1")
        self.assertTrue((outside / "usr/lib/modules/7.1/kernel/host.ko").exists())
        self.assertFalse((self.dir / "main/usr/lib/modules/7.1/kernel").exists())

    def test_adopting_ignores_the_directories_of_a_single_archive_initrd(self):
        # Then the "siblings" are the initrd's own top-level directories.
        make(self.dir, "usr/lib/modules/7.1/modules.dep.bin")
        make(self.dir, "opt/usr/lib/modules/7.1/kernel/x.ko", b"X")
        adopt_modules(self.dir, self.dir, "7.1")
        self.assertFalse((self.dir / "usr/lib/modules/7.1/kernel").exists())

    def test_adopting_refuses_a_symlinked_module_directory(self):
        make(self.dir, "main/usr/lib/modules/7.1/modules.dep.bin")
        (self.dir / "early/usr/lib/modules/7.1").mkdir(parents=True)
        (self.dir / "early/usr/lib/modules/7.1/kernel").symlink_to(Path.home())
        adopt_modules(self.dir, self.dir / "main", "7.1")
        self.assertFalse((self.dir / "main/usr/lib/modules/7.1/kernel").exists())


if __name__ == "__main__":
    unittest.main()
