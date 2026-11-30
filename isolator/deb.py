"""Read files out of a Debian package (.deb), as a stream.

A .deb is an `ar` archive whose `data.tar.xz` member holds the files. The
package comes from an ISO, so it is untrusted: the tar records are walked by
hand rather than with `tarfile` (which loads long-name records of any size
in memory), decompression has a memory limit and an output budget, and
links or devices are never followed or created. Nothing is written to disk.
"""
from __future__ import annotations

import lzma
from typing import BinaryIO, Callable

AR_MAGIC = b"!<arch>\n"
BLOCK = 512
XZ_MEMLIMIT = 256 << 20   # dpkg's xz presets need far less
BUDGET = 4 << 30          # decompressed bytes; a kernel package is ~0.5 GiB


class _Xz:
    """read() over an xz stream, refusing to produce more than `budget`."""

    def __init__(self, raw: BinaryIO, budget: int):
        self._raw, self._left, self._buf = raw, budget, bytearray()
        self._xz = lzma.LZMADecompressor(lzma.FORMAT_XZ, memlimit=XZ_MEMLIMIT)

    def read(self, n: int) -> bytes:
        while len(self._buf) < n and not self._xz.eof:
            chunk = self._raw.read(1 << 16) if self._xz.needs_input else b""
            if self._xz.needs_input and not chunk:
                raise ValueError("truncated Debian package")
            out = self._xz.decompress(chunk, max_length=1 << 20)
            self._left -= len(out)
            if self._left < 0:
                raise ValueError("Debian package too large once decompressed")
            self._buf += out
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data


def _skip(stream, n: int) -> None:
    """Advance by `n` bytes in bounded chunks: sizes come from the archive."""
    while n > 0:
        got = len(stream.read(min(n, 1 << 20)))
        if not got:
            raise ValueError("truncated Debian package")
        n -= got


def _data_archive(deb: BinaryIO) -> str:
    """Leave `deb` at the start of the data archive; return its member name."""
    if deb.read(len(AR_MAGIC)) != AR_MAGIC:
        raise ValueError("not a Debian package")
    while True:
        header = deb.read(60)
        if len(header) != 60 or header[58:] != b"`\n" or not header[48:58].strip().isdigit():
            raise ValueError("Debian package without a data archive")
        name, size = header[:16].decode("ascii", "replace").strip().rstrip("/"), int(header[48:58])
        if name.startswith("data.tar"):
            return name
        _skip(deb, size + size % 2)


def _tar_record(tar: _Xz) -> tuple[str, int, bool] | None:
    """Path, size and "is a regular file" of the next record; None at the end."""
    head = tar.read(BLOCK)
    if not head.strip(b"\0"):
        return None
    size = head[124:136].strip(b" \0")
    if len(head) != BLOCK or head[257:262] != b"ustar" or not size.isdigit():
        raise ValueError("unreadable Debian package: bad tar record")
    name = b"/".join(p.split(b"\0")[0] for p in (head[345:500], head[:100]) if p.strip(b"\0"))
    return name.decode("utf-8", "replace"), int(size, 8), head[156:157] in (b"0", b"\0")


def data_files(deb: BinaryIO, select: Callable[[str], str | None], count: int,
               max_size: int = 8 << 20, budget: int = BUDGET) -> dict[str, bytes]:
    """Regular files of the package. `select` gets each member path and
    returns the key to file it under, or None; reading stops after `count`
    files so the rest of a large package is not decompressed."""
    name = _data_archive(deb)
    if name != "data.tar.xz":  # what Debian builds; zstd is not in Python 3.13
        raise ValueError(f"unsupported Debian package compression: {name!r}")
    tar, found = _Xz(deb, budget), {}
    try:
        while len(found) < count and (record := _tar_record(tar)):
            path, size, regular = record
            key = select(path) if regular else None
            if key is not None and size > max_size:
                raise ValueError(f"{path!r}: too large ({size} bytes)")
            padded = size + (-size % BLOCK)
            if key is None:
                # Long-name and pax records land here too: skipped, never interpreted.
                _skip(tar, padded)
            else:
                found[key] = tar.read(padded)[:size]
    except (lzma.LZMAError, MemoryError) as err:
        raise ValueError(f"unreadable Debian package: {err}") from None
    return found
