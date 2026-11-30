import io
import lzma
import tarfile
import unittest

from isolator.deb import data_files


def ar(members: dict[str, bytes]) -> bytes:
    out = b"!<arch>\n"
    for name, data in members.items():
        out += b"%-16s%-12d%-6d%-6d%-8o%-10d`\n" % (name.encode(), 0, 0, 0, 0o100644, len(data))
        out += data + b"\n" * (len(data) % 2)
    return out


def tar_xz(entries: list[tarfile.TarInfo | tuple[str, bytes]]) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for e in entries:
            if isinstance(e, tarfile.TarInfo):
                tar.addfile(e)
                continue
            info = tarfile.TarInfo(e[0])
            info.size = len(e[1])
            tar.addfile(info, io.BytesIO(e[1]))
    return lzma.compress(raw.getvalue())


def deb(entries, data_name="data.tar.xz") -> io.BytesIO:
    return io.BytesIO(ar({"debian-binary": b"2.0\n", "control.tar.xz": tar_xz([("./control", b"x")]),
                          data_name: tar_xz(entries)}))


def pick(name: str) -> str | None:
    return name.rsplit("/", 1)[-1] if name.endswith(".ko.xz") else None


class DataFilesTest(unittest.TestCase):
    def test_returns_selected_files_under_their_key(self):
        d = deb([("./usr/share/doc/x", b"doc"), ("./usr/lib/modules/6.1/kernel/fs/exfat/exfat.ko.xz", b"EXFAT"),
                 ("./usr/lib/modules/6.1/kernel/drivers/block/loop.ko.xz", b"LOOP")])
        self.assertEqual(data_files(d, pick, 2), {"exfat.ko.xz": b"EXFAT", "loop.ko.xz": b"LOOP"})

    def test_links_are_never_followed(self):
        link = tarfile.TarInfo("./lib/exfat.ko.xz")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/shadow"
        self.assertEqual(data_files(deb([link]), pick, 1), {})

    def test_oversized_member_is_refused(self):
        with self.assertRaises(ValueError):
            data_files(deb([("./big.ko.xz", b"x" * 2000)]), pick, 1, max_size=1000)

    def test_decompressed_size_is_capped(self):
        bomb = deb([("./zeros", b"\0" * 300_000), ("./x.ko.xz", b"X")])
        with self.assertRaises(ValueError):
            data_files(bomb, pick, 1, budget=100_000)

    def test_long_name_records_are_skipped_not_interpreted(self):
        long = tarfile.TarInfo("./" + "d/" * 80 + "far.ko.xz")
        long.size = 3
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tar:
            tar.addfile(long, io.BytesIO(b"FAR"))
            near = tarfile.TarInfo("./near.ko.xz")
            near.size = 4
            tar.addfile(near, io.BytesIO(b"NEAR"))
        d = io.BytesIO(ar({"debian-binary": b"2.0\n", "data.tar.xz": lzma.compress(raw.getvalue())}))
        self.assertEqual(data_files(d, pick, 5), {"near.ko.xz": b"NEAR"})

    def test_corrupt_archive_is_a_value_error(self):
        good = deb([("./x.ko.xz", b"X")]).getvalue()
        cut = good.index(b"data.tar.xz") + 60
        for bad in (good[:cut + 20], good[:cut] + b"\xfd7zXZ\0" + b"junk" * 50,
                    ar({"data.tar.xz": lzma.compress(b"not a tar header" * 64)})):
            with self.assertRaises(ValueError):
                data_files(io.BytesIO(bad), pick, 1)

    def test_not_a_deb(self):
        for bad in (io.BytesIO(b"PK\x03\x04 not an ar archive"), deb([], data_name="data.tar.zst"),
                    io.BytesIO(ar({"debian-binary": b"2.0\n"}))):
            with self.assertRaises(ValueError):
                data_files(bad, pick, 1)


if __name__ == "__main__":
    unittest.main()
