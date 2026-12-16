import io
import tempfile
import unittest
from pathlib import Path

from isolator.blockdev import Candidate
from isolator.console import Console
from isolator.genmenu import MenuError, Outcome
from isolator.wizard import (Deps, choose_disk, choose_theme, copy_isos, make_menu,
                             ready_disk, run)

USB = Candidate("sdb", "USB01", "Stick", 64_000_000_000, None)
NVME = Candidate("nvme0n1", "SYS01", "SSD", 512_000_000_000, "nvme0n1 is not a USB disk (nvme)")


def console(*answers):
    replies = list(answers)
    out = io.StringIO()

    def read(prompt):
        out.write(prompt)
        if not replies:
            raise EOFError
        return replies.pop(0)
    return Console(read, out), out


class FakeDeps(Deps):
    def __init__(self, root, prepared=False, install_rc=0):
        self.calls = []
        super().__init__(
            list_candidates=lambda: [NVME, USB],
            data_partition=lambda dev: ("sdb2", None) if prepared else None,
            install=lambda argv: self.calls.append(("install", argv)) or install_rc,
            ensure_mounted=lambda dev: str(root),
            unmount=lambda dev: self.calls.append(("unmount", dev)),
            generate=lambda r: self.calls.append(("generate", r)) or Outcome([], [], [], ""),
            free_space=lambda r: 10**12)


class ChooseDiskTest(unittest.TestCase):
    def test_refused_disks_are_shown_with_the_reason(self):
        con, out = console("1")
        self.assertEqual(choose_disk(con, [NVME, USB]), USB)
        self.assertIn("not a USB disk", out.getvalue())
        self.assertIn("64.0 GB", out.getvalue())

    def test_refused_disk_without_model(self):
        con, out = console()
        choose_disk(con, [Candidate("sdc", "S", "", 8_000_000_000, "no medium")])
        self.assertIn("unknown model", out.getvalue())

    def test_disk_in_use_is_offered_with_a_warning(self):
        busy = Candidate("sdb", "USB01", "Stick", 64_000_000_000, None, ("/home",))
        con, out = console("1", "n")
        self.assertEqual(choose_disk(con, [busy]), busy)
        self.assertIn("IN USE: /home", out.getvalue())

    def test_no_usable_disk(self):
        con, out = console()
        self.assertIsNone(choose_disk(con, [NVME]))
        self.assertIn("No usable USB disk", out.getvalue())


class ReadyDiskTest(unittest.TestCase):
    def test_prepared_disk_is_kept(self):
        deps = FakeDeps("/x", prepared=True)
        self.assertTrue(ready_disk(console("1")[0], USB, deps))
        self.assertEqual(deps.calls, [])

    def test_blank_disk_not_confirmed(self):
        deps = FakeDeps("/x")
        self.assertFalse(ready_disk(console("n")[0], USB, deps))
        self.assertEqual(deps.calls, [])

    def test_confirmed_disk_runs_the_installer_with_its_serial(self):
        deps = FakeDeps("/x")
        self.assertTrue(ready_disk(console("y")[0], USB, deps))
        argv = deps.calls[0][1]
        self.assertEqual((argv[0], argv[2:]), ("sudo", ["/dev/sdb", "USB01"]))
        self.assertTrue(argv[1].endswith("install-multiboot.sh"))

    def test_prepared_disk_erased_on_request(self):
        deps = FakeDeps("/x", prepared=True)
        self.assertTrue(ready_disk(console("2", "y")[0], USB, deps))
        self.assertEqual(deps.calls[0][0], "install")

    def test_failed_installer_stops(self):
        con, out = console("y")
        self.assertFalse(ready_disk(con, USB, FakeDeps("/x", install_rc=1)))
        self.assertIn("failed", out.getvalue())


class ContentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = base / "MULTIBOOT"
        (self.root / "multiboot").mkdir(parents=True)
        self.src = base / "My Distro.iso"
        self.src.write_bytes(b"x" * 1000)
        self.other = base / "other.iso"
        self.other.write_bytes(b"y" * 10)

    def tearDown(self):
        self.tmp.cleanup()

    def test_copies_several_dropped_files(self):
        con, out = console("", f"'{self.src}' {self.other}", "")
        copy_isos(con, self.root, lambda r: 10**12)
        self.assertEqual(sorted(p.name for p in (self.root / "x86_64").iterdir()),
                         ["My-Distro.iso", "other.iso"])
        self.assertIn("My-Distro.iso", out.getvalue())

    def test_unbalanced_quote_is_reported_not_fatal(self):
        con, out = console("", "'oops.iso", "")
        copy_isos(con, self.root, lambda r: 10**12)
        self.assertIn("not found", out.getvalue())

    def test_bad_folder_is_asked_again(self):
        con, _ = console("my isos", "x86_64/tools", str(self.other), "")
        copy_isos(con, self.root, lambda r: 10**12)
        self.assertTrue((self.root / "x86_64" / "tools" / "other.iso").exists())

    def test_missing_file_and_full_disk_are_reported(self):
        con, out = console("", "/nope.iso", str(self.src), "")
        copy_isos(con, self.root, lambda r: 0)
        self.assertIn("not found", out.getvalue())
        self.assertIn("space", out.getvalue())

    def test_theme_choice_is_saved(self):
        choose_theme(console("3")[0], self.root)
        toml = (self.root / "multiboot" / "isolator.toml").read_text()
        self.assertIn('accent = "amber"', toml)

    def test_keeping_the_theme_writes_nothing(self):
        choose_theme(console("")[0], self.root)
        self.assertFalse((self.root / "multiboot" / "isolator.toml").exists())

    def test_theme_write_error_is_reported(self):
        (self.root / "multiboot").rmdir()
        con, out = console("2")
        choose_theme(con, self.root)
        self.assertIn("theme not changed", out.getvalue())

    def test_menu_write_error_is_reported(self):
        def fail(root):
            raise PermissionError("read-only")
        con, out = console()
        self.assertFalse(make_menu(con, self.root, fail))
        self.assertIn("read-only", out.getvalue())

    def test_menu_failure_is_reported(self):
        def fail(root):
            raise MenuError("broken")
        con, out = console()
        self.assertFalse(make_menu(con, self.root, fail))
        self.assertIn("broken", out.getvalue())


class RunTest(unittest.TestCase):
    def test_whole_journey(self):
        with tempfile.TemporaryDirectory() as tmp:
            deps = FakeDeps(tmp)
            # disk 1, erase: yes, folder: default, no ISO, keep theme, unmount: yes
            con, out = console("1", "y", "", "", "", "y")
            self.assertEqual(run(con, deps), 0)
            self.assertEqual([c[0] for c in deps.calls], ["install", "generate", "unmount"])

    def test_no_disk(self):
        deps = FakeDeps("/x")
        deps.list_candidates = lambda: [NVME]
        self.assertEqual(run(console()[0], deps), 1)


if __name__ == "__main__":
    unittest.main()
