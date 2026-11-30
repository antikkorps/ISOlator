import gzip
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from isolator.addon import AddonError
from isolator.casper import PatchError
from isolator.cpio import S_IFDIR, S_IFREG, build_newc, scan_newc
from isolator.dinstaller import MOUNT_SCRIPT, build_di_addon, modules_dir, patch_cdrom_detect
from isolator.iso9660 import Iso
from tests.isobuilder import build_iso
from tests.test_deb import ar, tar_xz

POSTINST = """#! /bin/sh
set -e
mount | grep -q 'on /cdrom' && set_suite_and_codename && exit 0
log "Searching for Debian installation media..."
while true; do
	WRONG=
	devices="$(list-devices cd; list-devices maybe-usb-floppy)"
done
set_suite_and_codename
"""
INFO = "var/lib/dpkg/info/cdrom-detect.postinst"


def initrd(postinst: str = POSTINST, version: str = "6.1.0-9-amd64") -> bytes:
    return gzip.compress(build_newc({f"usr/lib/modules/{version}/modules.dep": (b"", 0o644),
                                     INFO: (postinst.encode(), 0o755)}))


def kernel_deb(version: str = "6.1.0-9-amd64") -> bytes:
    mods = f"./usr/lib/modules/{version}/kernel"
    return ar({"debian-binary": b"2.0\n",
               "data.tar.xz": tar_xz([(f"{mods}/fs/exfat/exfat.ko.xz", b"EXFAT"),
                                      (f"{mods}/drivers/block/loop.ko.xz", b"LOOP")])})


class PatchTest(unittest.TestCase):
    def test_hook_runs_before_the_scan_and_a_mounted_cdrom_ends_it(self):
        out = patch_cdrom_detect(POSTINST)
        self.assertIn(f"/{MOUNT_SCRIPT} || true\nwhile ! mount | grep -q 'on /cdrom'; do\n\tWRONG=\n", out)
        self.assertNotIn("while true", out)

    def test_unknown_version_is_refused(self):
        for text in ("#!/bin/sh\nexit 0\n", POSTINST + "while true; do\n\t:\ndone\n"):
            with self.assertRaises(PatchError):
                patch_cdrom_detect(text)


class ModulesDirTest(unittest.TestCase):
    def test_real_directory_of_the_single_kernel(self):
        modes = {"lib": 0o120777, "usr/lib/modules": S_IFDIR | 0o755,
                 "usr/lib/modules/6.1.0-9-amd64": S_IFDIR | 0o755,
                 "usr/lib/modules/6.1.0-9-amd64/kernel": S_IFDIR | 0o755}
        self.assertEqual(modules_dir(modes), "usr/lib/modules/6.1.0-9-amd64")
        self.assertEqual(modules_dir({"lib/modules/6.1": S_IFDIR | 0o755}), "lib/modules/6.1")

    def test_refuses_zero_several_or_odd_kernels(self):
        d = S_IFDIR | 0o755
        for modes in ({}, {"lib/modules/6.1": d, "lib/modules/6.2": d}, {"lib/modules/-evil": d},
                      {"lib/modules/6.1": 0o120777}, {"lib/modules/6.1": S_IFREG | 0o644}):
            with self.assertRaises(ValueError):
                modules_dir(modes)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, pool: dict, postinst: str = POSTINST) -> bytes:
        tree = {"install.amd": {"initrd.gz": initrd(postinst)}, "pool": {"main": {"l": pool}}}
        with Iso(build_iso(Path(self.tmp.name) / "t.iso", tree)) as iso:
            return build_di_addon(iso, "install.amd/initrd.gz")

    def test_addon_holds_modules_hook_and_patched_postinst(self):
        deb = "linux-image-6.1.0-9-amd64_6.1.27-1_amd64.deb"
        addon = self.build({"linux-signed-amd64": {deb: kernel_deb()}})
        mods = "usr/lib/modules/6.1.0-9-amd64/kernel"
        names = {f"{mods}/fs/exfat/exfat.ko.xz", f"{mods}/drivers/block/loop.ko.xz", MOUNT_SCRIPT, INFO}
        modes, files = scan_newc(io.BytesIO(addon), names)
        self.assertEqual(set(files), names)
        self.assertEqual(files[f"{mods}/fs/exfat/exfat.ko.xz"], b"EXFAT")
        self.assertEqual(files[INFO].decode(), patch_cdrom_detect(POSTINST))
        self.assertEqual(modes[MOUNT_SCRIPT] & 0o777, 0o755)
        self.assertEqual(modes[INFO] & 0o777, 0o755)

    def test_unsigned_kernel_package_is_found_too(self):
        deb = "linux-image-6.1.0-9-amd64-unsigned_6.1.27-1_amd64.deb"
        self.assertTrue(self.build({"linux": {deb: kernel_deb()}}))

    def test_missing_kernel_package_or_module(self):
        other = {"linux": {"linux-image-6.9.9-amd64_6.9-1_amd64.deb": kernel_deb("6.9.9-amd64")}}
        wrong = {"linux": {"linux-image-6.1.0-9-amd64_6.1.27-1_amd64.deb": kernel_deb("6.9.9-amd64")}}
        for pool in ({"lame": {"x": b""}}, other, wrong):
            with self.assertRaises(AddonError):
                self.build(pool)

    def test_corrupt_initrd_or_package_is_refused_not_a_crash(self):
        name = "linux-image-6.1.0-9-amd64_6.1.27-1_amd64.deb"
        good = {"linux": {name: kernel_deb()}}
        cases = [({"install.amd": {"initrd.gz": b"not gzip"}, "pool": {"main": {"l": good}}}),
                 ({"install.amd": {"initrd.gz": gzip.compress(b"not cpio" * 40)}, "pool": {"main": {"l": good}}}),
                 ({"install.amd": {"initrd.gz": initrd()[:len(initrd()) // 2]}, "pool": {"main": {"l": good}}}),
                 ({"install.amd": {"initrd.gz": initrd()},
                   "pool": {"main": {"l": {"linux": {name: kernel_deb()[:len(kernel_deb()) // 2]}}}}})]
        for i, tree in enumerate(cases):
            with Iso(build_iso(Path(self.tmp.name) / f"c{i}.iso", tree)) as iso:
                with self.assertRaises((AddonError, ValueError)):
                    build_di_addon(iso, "install.amd/initrd.gz")

    def test_unknown_cdrom_detect_is_refused(self):
        deb = {"linux": {"linux-image-6.1.0-9-amd64_6.1.27-1_amd64.deb": kernel_deb()}}
        with self.assertRaises(PatchError):
            self.build(deb, postinst="#!/bin/sh\nexit 0\n")


class MountScriptTest(unittest.TestCase):
    SCRIPT = Path(__file__).parent.parent / "isolator" / "di-mount-iso.sh"

    def test_is_valid_posix_shell(self):
        subprocess.run(["sh", "-n", str(self.SCRIPT)], check=True)

    def test_every_mount_is_read_only(self):
        mounts = [line for line in self.SCRIPT.read_text().splitlines()
                  if "mount -t" in line and not line.lstrip().startswith("#")]
        self.assertEqual(len(mounts), 2)
        for line in mounts:
            self.assertRegex(line, r"-o ro\b")


if __name__ == "__main__":
    unittest.main()
