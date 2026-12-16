import json
import unittest

from isolator.mount import MountError, data_partition, ensure_mounted, find_data_partition, unmount


def tree(mountpoints, label="MULTIBOOT", fstype="exfat"):
    return json.dumps({"blockdevices": [{
        "name": "sdb", "label": None, "fstype": None, "mountpoints": [None],
        "children": [
            {"name": "sdb1", "label": "MBOOT-EFI", "fstype": "vfat", "mountpoints": [None]},
            {"name": "sdb2", "label": label, "fstype": fstype, "mountpoints": mountpoints},
        ]}]})


class FindTest(unittest.TestCase):
    def test_unmounted_partition(self):
        self.assertEqual(find_data_partition(tree([None])), ("sdb2", None))

    def test_mounted_partition(self):
        self.assertEqual(find_data_partition(tree(["/media/u/MULTIBOOT"])),
                         ("sdb2", "/media/u/MULTIBOOT"))

    def test_disk_not_prepared(self):
        self.assertIsNone(find_data_partition(tree([None], label="DATA")))

    def test_label_on_another_file_system_is_ignored(self):
        self.assertIsNone(find_data_partition(tree([None], fstype="ntfs")))


class EnsureMountedTest(unittest.TestCase):
    def test_mounts_with_udisksctl_then_reads_the_mount_point(self):
        answers = [tree([None]), "", tree(["/media/u/MULTIBOOT"])]
        calls = []

        def run(*argv):
            calls.append(argv)
            return answers.pop(0)
        self.assertEqual(ensure_mounted("/dev/sdb", run), "/media/u/MULTIBOOT")
        self.assertEqual(calls[1][:4], ("udisksctl", "mount", "-b", "/dev/sdb2"))

    def test_already_mounted_is_left_alone(self):
        calls = []

        def run(*argv):
            calls.append(argv)
            return tree(["/mnt/x"])
        self.assertEqual(ensure_mounted("/dev/sdb", run), "/mnt/x")
        self.assertEqual(len(calls), 1)

    def test_unprepared_disk_is_an_error(self):
        with self.assertRaises(MountError):
            ensure_mounted("/dev/sdb", lambda *a: tree([None], label="DATA"))


class PreparedTest(unittest.TestCase):
    def test_prepared_disk(self):
        self.assertEqual(data_partition("/dev/sdb", lambda *a: tree([None])), ("sdb2", None))

    def test_blank_disk(self):
        blank = json.dumps({"blockdevices": [{"name": "sdb", "label": None,
                                               "fstype": None, "mountpoints": [None]}]})
        self.assertIsNone(data_partition("/dev/sdb", lambda *a: blank))


class UnmountTest(unittest.TestCase):
    def test_unmounts_a_mounted_partition(self):
        calls = []

        def run(*argv):
            calls.append(argv)
            return tree(["/media/u/MULTIBOOT"])
        unmount("/dev/sdb", run)
        self.assertEqual(calls[1], ("udisksctl", "unmount", "-b", "/dev/sdb2"))

    def test_nothing_to_do_when_not_mounted(self):
        calls = []

        def run(*argv):
            calls.append(argv)
            return tree([None])
        unmount("/dev/sdb", run)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
