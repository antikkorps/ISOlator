import io
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from isolator.cpio import S_IFDIR, S_IFREG, build_newc, scan_newc


class CpioTest(unittest.TestCase):
    def test_archive_extracts_with_system_cpio(self):
        files = {
            "scripts/casper-helpers": (b"#!/bin/sh\necho hi\n", 0o755),
            "usr/lib/modules/1.0/kernel/fs/exfat/exfat.ko.zst": (b"\x28\xb5\x2f\xfd" + b"z" * 1001, 0o644),
        }
        archive = build_newc(files)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["cpio", "-id", "--quiet"], input=archive, cwd=tmp, check=True)
            for name, (data, mode) in files.items():
                path = Path(tmp) / name
                self.assertEqual(path.read_bytes(), data)
                self.assertEqual(path.stat().st_mode & 0o777, mode)

    def test_parent_directories_are_listed_once_before_files(self):
        archive = build_newc({"a/b/c": (b"x", 0o644), "a/b/d": (b"y", 0o644)})
        names = subprocess.run(["cpio", "-t", "--quiet"], input=archive,
                               capture_output=True, check=True).stdout.decode().split()
        self.assertEqual(names, ["a", "a/b", "a/b/c", "a/b/d"])

    def test_rejects_unsafe_paths(self):
        for bad in ("/abs", "../up", "a/../b", ""):
            with self.assertRaises(ValueError):
                build_newc({bad: (b"", 0o644)})


class ScanTest(unittest.TestCase):
    ARCHIVE = build_newc({"usr/lib/modules/6.1/modules.dep": (b"dep", 0o644),
                          "var/info/x.postinst": (b"#!/bin/sh\n" * 300, 0o755)})

    def test_lists_every_entry_and_reads_only_the_wanted_ones(self):
        modes, files = scan_newc(io.BytesIO(self.ARCHIVE), {"var/info/x.postinst"},
                                 re.compile(r"usr/lib/modules/[^/]+\Z"))
        # Only the listed names are kept: an initrd is untrusted and may hold millions.
        self.assertEqual(modes, {"usr/lib/modules/6.1": S_IFDIR | 0o755,
                                 "var/info/x.postinst": S_IFREG | 0o755})
        self.assertEqual(files, {"var/info/x.postinst": b"#!/bin/sh\n" * 300})

    def test_wanted_symlink_is_not_read(self):
        # A symlink's "content" is its target: never hand it back as a file.
        link = self.ARCHIVE.replace(b"%08X" % (S_IFREG | 0o755), b"%08X" % (0o120000 | 0o777))
        self.assertEqual(scan_newc(io.BytesIO(link), {"var/info/x.postinst"})[1], {})

    def test_sizes_must_be_plain_hexadecimal(self):
        # int(x, 16) alone would accept "-", "+", "_" and spaces.
        for field in (b"-0000003", b"+0000003", b"0_000003", b"     3  "):
            bad = self.ARCHIVE.replace(b"00000003", field, 1)
            self.assertNotEqual(bad, self.ARCHIVE)
            with self.assertRaises(ValueError):
                scan_newc(io.BytesIO(bad), set())

    def test_oversized_archives_are_refused(self):
        with self.assertRaises(ValueError):
            scan_newc(io.BytesIO(self.ARCHIVE), set(), max_total=1000)
        with self.assertRaises(ValueError):
            scan_newc(io.BytesIO(self.ARCHIVE), set(), max_entries=3)

    def test_truncated_or_foreign_data_is_an_error(self):
        for bad in (self.ARCHIVE[:200], b"not a cpio archive" * 20, b""):
            with self.assertRaises(ValueError):
                scan_newc(io.BytesIO(bad), set())


if __name__ == "__main__":
    unittest.main()
