import unittest

from isolator.blockdev import (Candidate, DiskInfo, check_disk, parse_candidates,
                               parse_disk, root_names)


def disk(**kw):
    base = dict(name="sdb", serial="ABC123", tran="usb", holds_root=False,
                rdev=(8, 16))
    base.update(kw)
    return DiskInfo(**base)


class CheckDiskTest(unittest.TestCase):
    def test_matching_usb_disk_is_accepted(self):
        self.assertIsNone(check_disk(disk(), "ABC123"))

    def test_wrong_serial_is_refused(self):
        # Two disks of the same model differ by a single character.
        self.assertIn("serial", check_disk(disk(serial="ABC12Q"), "ABC123"))

    def test_empty_expected_serial_is_refused(self):
        self.assertIn("serial", check_disk(disk(serial=""), ""))

    def test_non_usb_disk_is_refused(self):
        self.assertIn("USB", check_disk(disk(tran="nvme"), "ABC123"))

    def test_system_disk_is_refused(self):
        self.assertIn("system", check_disk(disk(holds_root=True), "ABC123"))


LSBLK_JSON = """{"blockdevices": [{"name": "sda", "serial": " CD99X ",
  "tran": "usb", "maj:min": "8:0"}]}"""


class ParseTest(unittest.TestCase):
    def test_raw_inverse_listing_gives_every_parent_disk(self):
        raw = "vg-root\nnvme0n1p3\nnvme0n1\n"
        self.assertEqual(root_names(raw), {"vg-root", "nvme0n1p3", "nvme0n1"})

    def test_parse_disk(self):
        info = parse_disk(LSBLK_JSON, root={"nvme0n1"})
        self.assertEqual(info, DiskInfo("sda", "CD99X", "usb", False, (8, 0)))

    def test_parse_disk_holding_root(self):
        self.assertTrue(parse_disk(LSBLK_JSON, root={"sda2", "sda"}).holds_root)


LIST_JSON = """{"blockdevices": [
  {"name": "sda", "serial": "USB01", "tran": "usb", "size": 128043712512,
   "model": "Cruzer ", "maj:min": "8:0", "type": "disk"},
  {"name": "nvme0n1", "serial": "SYS01", "tran": "nvme", "size": 128043712512,
   "model": "SK hynix", "maj:min": "259:0", "type": "disk"},
  {"name": "loop0", "serial": null, "tran": null, "size": 4096,
   "model": null, "maj:min": "7:0", "type": "loop"},
  {"name": "sdc", "serial": "USB02", "tran": "usb", "size": 64000000000,
   "model": "Stick", "maj:min": "8:32", "type": "disk"},
  {"name": "sdd", "serial": "", "tran": "usb", "size": 8000000000,
   "model": "NoSerial", "maj:min": "8:48", "type": "disk"},
  {"name": "sde", "serial": "RDR01", "tran": "usb", "size": 0,
   "model": "Card reader", "maj:min": "8:64", "type": "disk"}
]}"""

IN_USE_JSON = """{"blockdevices": [
  {"name": "sdb", "serial": "A1", "tran": "usb", "size": 64000000000, "model": "X",
   "type": "disk", "label": null, "mountpoints": [null], "children": [
     {"name": "sdb1", "label": "home", "type": "part", "mountpoints": ["/home"]},
     {"name": "sdb2", "label": null, "type": "part", "mountpoints": ["[SWAP]"]},
     {"name": "sdb3", "label": null, "type": "part", "mountpoints": [null]}]},
  {"name": "sdc", "serial": "B2", "tran": "usb", "size": 64000000000, "model": "Y",
   "type": "disk", "label": null, "mountpoints": [null], "children": [
     {"name": "sdc1", "label": "MBOOT-EFI", "type": "part", "mountpoints": [null]},
     {"name": "sdc2", "label": "MULTIBOOT", "type": "part",
      "mountpoints": ["/media/u/MULTIBOOT"]}]}
]}"""


class CandidatesTest(unittest.TestCase):
    def setUp(self):
        found = parse_candidates(LIST_JSON, root={"sdc", "sdc2"})
        self.by_name = {c.name: c for c in found}

    def test_only_whole_disks_are_listed(self):
        self.assertNotIn("loop0", self.by_name)

    def test_usb_disk_is_usable(self):
        self.assertEqual(self.by_name["sda"],
                         Candidate("sda", "USB01", "Cruzer", 128043712512, None))

    def test_internal_disk_is_refused(self):
        self.assertIn("USB", self.by_name["nvme0n1"].refusal)

    def test_usb_disk_holding_the_system_is_refused(self):
        self.assertIn("system", self.by_name["sdc"].refusal)

    def test_disk_without_serial_is_refused(self):
        # The installer's guard rail needs a serial to name the disk.
        self.assertIn("serial", self.by_name["sdd"].refusal)

    def test_empty_reader_is_refused(self):
        self.assertIn("medium", self.by_name["sde"].refusal)

    def test_serial_spaces_are_removed_as_the_installer_does(self):
        found = parse_candidates(LIST_JSON.replace('"USB01"', '" USB 01 "'), root=set())
        self.assertEqual(found[0].serial, "USB01")

    def test_mounted_partitions_are_listed(self):
        found = parse_candidates(IN_USE_JSON, root=set())
        self.assertEqual(found[0].in_use, ("/home", "[SWAP]"))
        self.assertIsNone(found[0].refusal)

    def test_isolator_partitions_are_not_a_concern(self):
        found = parse_candidates(IN_USE_JSON, root=set())
        self.assertEqual(found[1].in_use, ())

    def test_device_path(self):
        self.assertEqual(self.by_name["sda"].path, "/dev/sda")


if __name__ == "__main__":
    unittest.main()
