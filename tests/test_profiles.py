import tempfile
import unittest
from pathlib import Path

from isolator.addon import AddonError
from isolator.iso9660 import Iso
from isolator.profiles import detect, menu_args, readable_name
from tests.isobuilder import build_iso

EFI = {"EFI": {"BOOT": {"BOOTX64.EFI": b"efi"}}}

UBUNTU_LOOPBACK = b"""
menuentry "Try or Install Ubuntu" {
    set gfxpayload=keep
    linux  /casper/vmlinuz  iso-scan/filename=${iso_path} --- quiet splash
    initrd /casper/initrd
}
menuentry "Ubuntu (safe graphics)" {
    linux  /casper/vmlinuz nomodeset  iso-scan/filename=${iso_path} --- quiet splash
}
"""

MINT_GRUB = (b'menuentry "Start Linux Mint" --class linuxmint {\n'
             b"\tlinux\t/casper/vmlinuz  boot=casper uuid=6e72f523 username=mint "
             b"iso-scan/filename=${iso_path} quiet splash --\n\tinitrd\t/casper/initrd.lz\n}\n")


DEBIAN_LIVE_GRUB = (b'menuentry "Live system (amd64)" --hotkey=l {\n'
                    b"\tlinux\t/live/vmlinuz-6.12 boot=live components quiet splash findiso=${iso_path}\n"
                    b"\tinitrd\t/live/initrd.img-6.12\n}\n")


def fake_addon(iso):
    return b"ADDON"


POP_DIR = "casper_pop-os_26.04_amd64_generic_debug_226"
POP_GRUB = (b'if [ -n "$iso_path" ]; then\n'
            b'\textra_kernel_parameters="$extra_kernel_parameters iso-scan/filename=${iso_path}"\nfi\n'
            b'menuentry "Try or Install Pop_OS" --class pop-os {\n'
            b"\tlinux /" + POP_DIR.encode() + b"/vmlinuz.efi root=live:CDLABEL=Pop_OS_26.04_amd64 rd.live.image "
            b"rd.live.dir=/" + POP_DIR.encode() + b" rd.live.squashimg=filesystem.squashfs quiet splash "
            b"$extra_kernel_parameters ---\n"
            b"\tinitrd /" + POP_DIR.encode() + b"/initrd.gz\n}\n")


def fake_dracut_addon(iso, initrd, squashfs):
    return f"DRACUT:{initrd}:{squashfs}".encode()


def fake_di_addon(iso, initrd):
    return b"DI:" + initrd.encode()


class ProfilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def detect(self, tree, rel="/x/test.iso", label="TESTISO"):
        path = build_iso(Path(self.tmp.name) / "t.iso", {**EFI, **tree}, label=label)
        with Iso(path) as iso:
            return detect(iso, rel, build_addon=fake_addon, build_di_addon=fake_di_addon,
                          build_dracut_addon=fake_dracut_addon)

    def test_anaconda(self):
        r = self.detect({".treeinfo": b"[release]\nname = Rocky Linux\nversion = 10.3\nshort = Rocky\n",
                         "images": {"pxeboot": {"vmlinuz": b"k", "initrd.img": b"i"}}})
        self.assertEqual(r.title, "Rocky Linux 10.3 - install")
        self.assertEqual(r.css_class, "rocky")
        self.assertIn("inst.stage2=hd:LABEL=$isolabel:$iso", r.body)
        self.assertEqual(r.category, "install")

    def test_fedora_live_uses_volume_label(self):
        r = self.detect({"LiveOS": {"squashfs.img": b"s"},
                         "images": {"pxeboot": {"vmlinuz": b"k", "initrd.img": b"i"}}},
                        rel="/Fedora-Workstation-Live-45-1.4.x86_64.iso", label="Fedora-WS-Live-45")
        self.assertIn("root=live:CDLABEL=Fedora-WS-Live-45", r.body)
        self.assertEqual(r.title, "Fedora Workstation Live 45 1.4 - live")
        self.assertEqual(r.category, "live")

    def test_fedora_live_refuses_unsafe_label(self):
        r = self.detect({"LiveOS": {"squashfs.img": b"s"},
                         "images": {"pxeboot": {"vmlinuz": b"k", "initrd.img": b"i"}}}, label="a;reboot")
        self.assertTrue(r.refusal)

    def test_loopback(self):
        r = self.detect({"boot": {"grub": {"loopback.cfg": b"menuentry x {}"}}})
        self.assertIn("configfile /boot/grub/loopback.cfg", r.body)

    def test_ubuntu_casper(self):
        r = self.detect({"casper": {"vmlinuz": b"k", "initrd": b"i"},
                         "boot": {"grub": {"loopback.cfg": UBUNTU_LOOPBACK}}})
        self.assertEqual(r.addon, b"ADDON")
        self.assertIn("linux  (loop)/casper/vmlinuz iso-scan/filename=$iso --- quiet splash\n", r.body)
        self.assertIn("initrd (loop)/casper/initrd $addon\n", r.body)

    def test_mint_casper_reads_grub_cfg_through_loopback(self):
        r = self.detect({"casper": {"vmlinuz": b"k", "initrd.lz": b"i"},
                         "boot": {"grub": {"loopback.cfg": b"source /boot/grub/grub.cfg\n",
                                           "grub.cfg": MINT_GRUB}}})
        self.assertIn("boot=casper uuid=6e72f523 username=mint iso-scan/filename=$iso quiet splash --", r.body)
        self.assertIn("(loop)/casper/initrd.lz $addon", r.body)

    def test_injected_initrd_name_is_refused(self):
        evil = "initrd\n    chainloader /evil.efi\n    boot\n#"
        r = self.detect({"casper": {"vmlinuz": b"k", evil: b"i"},
                         "boot": {"grub": {"loopback.cfg": UBUNTU_LOOPBACK}}})
        self.assertTrue(r.refusal)
        self.assertNotIn("chainloader", r.body)

    def test_injected_treeinfo_class_falls_back(self):
        r = self.detect({".treeinfo": b'[release]\nname = R\nshort = x"}fi;reboot;if\n',
                         "images": {"pxeboot": {"vmlinuz": b"k", "initrd.img": b"i"}}})
        self.assertEqual(r.css_class, "redhat")

    def test_anaconda_without_initrd_is_refused(self):
        r = self.detect({".treeinfo": b"[release]\nname = R\n",
                         "images": {"pxeboot": {"vmlinuz": b"k"}}})
        self.assertTrue(r.refusal)

    def test_debian_live_boots_with_findiso(self):
        r = self.detect({"live": {"vmlinuz": b"k", "vmlinuz-6.12": b"k", "initrd.img": b"i",
                                  "filesystem.squashfs": b"s"},
                         "boot": {"grub": {"grub.cfg": DEBIAN_LIVE_GRUB}}},
                        rel="/x/debian-live-13.8.0-amd64-gnome.iso", label="d-live 13.8.0 gn amd64")
        self.assertEqual(r.title, "Debian live 13.8.0 gnome - live")
        self.assertEqual(r.css_class, "debian")
        self.assertIn("linux  (loop)/live/vmlinuz boot=live components quiet splash findiso=$iso\n", r.body)
        self.assertIn("initrd (loop)/live/initrd.img\n", r.body)
        self.assertIsNone(r.addon)

    def test_debian_live_pairs_versioned_kernel_and_initrd(self):
        r = self.detect({"live": {"vmlinuz-6.12": b"k", "initrd.img-6.9": b"old", "initrd.img-6.12": b"i"},
                         "boot": {"grub": {"grub.cfg": b"linux /live/vmlinuz-6.12 boot=live\n"}}})
        self.assertIn("linux  (loop)/live/vmlinuz-6.12 findiso=$iso boot=live\n", r.body)
        self.assertIn("initrd (loop)/live/initrd.img-6.12\n", r.body)

    def test_debian_live_without_matching_initrd_is_refused(self):
        r = self.detect({"live": {"vmlinuz-6.12": b"k", "initrd.img-6.9": b"old"},
                         "boot": {"grub": {"grub.cfg": b"linux /live/vmlinuz-6.12 boot=live\n"}}})
        self.assertIn("live-boot", r.refusal)

    def test_debian_live_with_unsafe_menu_is_refused(self):
        r = self.detect({"live": {"vmlinuz": b"k", "initrd.img": b"i"},
                         "boot": {"grub": {"grub.cfg": b"linux /live/vmlinuz boot=live; reboot\n"}}})
        self.assertIn("live-boot", r.refusal)

    def test_debian_installer_prefers_graphical_and_loads_the_addon(self):
        r = self.detect({"install.amd": {"vmlinuz": b"k", "initrd.gz": b"i", "gtk": {"initrd.gz": b"g"}}},
                        rel="/x/debian-13.8.0-amd64-DVD-1.iso")
        self.assertEqual((r.title, r.css_class, r.category), ("Debian 13.8.0 DVD 1 - install", "debian", "install"))
        # The ISO path stays before "---": what follows is copied to the installed system.
        self.assertIn("linux  (loop)/install.amd/vmlinuz iso-scan/filename=$iso vga=788 --- quiet\n", r.body)
        self.assertIn("initrd (loop)/install.amd/gtk/initrd.gz $addon\n", r.body)
        self.assertEqual(r.addon, b"DI:install.amd/gtk/initrd.gz")

    def test_debian_text_installer_and_missing_initrd(self):
        r = self.detect({"install.amd": {"vmlinuz": b"k", "initrd.gz": b"i"}})
        self.assertEqual(r.addon, b"DI:install.amd/initrd.gz")
        r = self.detect({"install.amd": {"vmlinuz": b"k"}})
        self.assertIn("debian-installer", r.refusal)

    def test_debian_installer_addon_failure_is_a_refusal(self):
        def failing(iso, initrd):
            raise AddonError("no linux-image package")
        tree = {**EFI, "install.amd": {"vmlinuz": b"k", "initrd.gz": b"i"}}
        with Iso(build_iso(Path(self.tmp.name) / "f.iso", tree)) as iso:
            self.assertIn("no linux-image package", detect(iso, "/d.iso", build_di_addon=failing).refusal)
            # The real builder on a bogus initrd must refuse too, never raise.
            self.assertIn("debian-installer", detect(iso, "/d.iso", build_addon=fake_addon).refusal)

    def pop_tree(self, **files):
        content = {"vmlinuz.efi": b"k", "initrd.gz": b"i", "filesystem.squashfs": b"s", **files}
        return {POP_DIR: {k: v for k, v in content.items() if v is not None},
                "boot": {"grub": {"grub.cfg": POP_GRUB, "loopback.cfg": b"source /boot/grub/grub.cfg\n"}}}

    def test_pop_os_dracut_live_gets_an_exfat_addon(self):
        r = self.detect(self.pop_tree(), rel="/x/pop-os_26.04_amd64_generic_8.iso")
        self.assertEqual((r.title, r.css_class), ("Pop os 26.04 amd64 generic 8 - live", "pop"))
        self.assertIn(f"linux  (loop)/{POP_DIR}/vmlinuz.efi iso-scan/filename=$iso root=live:CDLABEL=Pop_OS_26.04_amd64 "
                      f"rd.live.image rd.live.dir=/{POP_DIR} rd.live.squashimg=filesystem.squashfs quiet splash ---\n",
                      r.body)
        self.assertIn(f"initrd (loop)/{POP_DIR}/initrd.gz $addon\n", r.body)
        self.assertEqual(r.addon, f"DRACUT:{POP_DIR}/initrd.gz:{POP_DIR}/filesystem.squashfs".encode())

    def test_dracut_live_reads_one_entry_only(self):
        # Kernel, arguments, initrd and squashfs must come from the same entry.
        tree = self.pop_tree()
        rescue = b"menuentry r {\n\tlinux /boot/rescue quiet\n\tinitrd /boot/rescue.img\n}\n"
        tree["boot"]["grub"]["grub.cfg"] = rescue + POP_GRUB
        self.assertIn("(ISO menu)", self.detect(tree).title)   # first entry is not a dracut live
        other = b"# rd.live.squashimg=other.img\ninitrd /boot/other.img\n" + POP_GRUB + rescue
        tree["boot"]["grub"]["grub.cfg"] = other
        r = self.detect(tree)
        self.assertEqual(r.addon, f"DRACUT:{POP_DIR}/initrd.gz:{POP_DIR}/filesystem.squashfs".encode())

    def test_dracut_live_dir_on_another_line_does_not_match(self):
        tree = self.pop_tree()
        tree["boot"]["grub"]["grub.cfg"] = b"linux /k quiet\n# rd.live.dir=/x\ninitrd /i\n"
        self.assertIn("(ISO menu)", self.detect(tree).title)

    def test_dracut_live_failures_are_refusals(self):
        def failing(iso, initrd, squashfs):
            raise AddonError("exfat module not found")
        tree = {**EFI, **self.pop_tree()}
        with Iso(build_iso(Path(self.tmp.name) / "p.iso", tree)) as iso:
            self.assertIn("exfat module not found", detect(iso, "/p.iso", build_dracut_addon=failing).refusal)
        no_initrd = self.pop_tree()
        no_initrd["boot"]["grub"]["grub.cfg"] = POP_GRUB.split(b"\tinitrd")[0] + b"}\n"
        self.assertIn("no initrd line", self.detect(no_initrd).refusal)
        self.assertIn("dracut live", self.detect(self.pop_tree(**{"vmlinuz.efi": None})).refusal)

    def test_pop_os_without_its_squashfs_is_refused(self):
        self.assertIn("dracut live", self.detect(self.pop_tree(**{"filesystem.squashfs": None})).refusal)

    def test_unknown_iso(self):
        self.assertIsNone(self.detect({"README": b"hi"}))


class MenuArgsTest(unittest.TestCase):
    def test_adds_iso_scan_when_missing(self):
        self.assertEqual(menu_args("linux /casper/vmlinuz --- quiet splash"),
                         "iso-scan/filename=$iso --- quiet splash")

    def test_other_iso_parameter(self):
        self.assertEqual(menu_args("linux /live/vmlinuz boot=live findiso=${iso_path}", "findiso"),
                         "boot=live findiso=$iso")

    def test_whole_token_grub_variables_are_dropped(self):
        # Unset in our menu, they would expand to nothing anyway.
        self.assertEqual(menu_args("linux /k quiet $extra_kernel_parameters ${locale_opts} ---"),
                         "iso-scan/filename=$iso quiet ---")
        for bad in ("linux /k a$b", "linux /k x=${y}", "linux /k ${a}${b}", "linux /k ${a;reboot}"):
            with self.assertRaises(ValueError):
                menu_args(bad)

    def test_refuses_unsafe_characters(self):
        for bad in ("linux /casper/vmlinuz quiet; reboot", "linux /casper/vmlinuz $(evil)",
                    'linux /casper/vmlinuz "x"', "linux /casper/vmlinuz a`b`"):
            with self.assertRaises(ValueError):
                menu_args(bad)

    def test_no_linux_line(self):
        with self.assertRaises(ValueError):
            menu_args("menuentry x {}")


class ReadableNameTest(unittest.TestCase):
    def test_strips_arch_and_separators(self):
        self.assertEqual(readable_name("linuxmint-22.3-cinnamon-64bit.iso"), "Linuxmint 22.3 cinnamon")


if __name__ == "__main__":
    unittest.main()
