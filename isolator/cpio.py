"""Writer for the cpio "newc" format, the one the Linux kernel unpacks as an
initramfs. GRUB can load several initrds; the kernel unpacks them in order,
so a small archive appended after the distro's own initrd overrides or adds
files without rebuilding the original.

The reader lists an existing initrd and pulls single files out of it, in
Python: unpacking one on disk would need root for its device nodes."""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import BinaryIO

S_IFMT, S_IFDIR, S_IFREG = 0o170000, 0o040000, 0o100000
MAGIC, HEADER = b"070701", 110
# int(x, 16) alone would also accept signs, "_" and spaces.
_HEADER_RE = re.compile(rb"070701[0-9A-Fa-f]{104}\Z")
_NOTHING = re.compile(r"(?!)")


def _check(name: str) -> None:
    p = PurePosixPath(name)
    if not name or p.is_absolute() or ".." in p.parts:
        raise ValueError(f"unsafe path in cpio archive: {name!r}")


def _pad4(n: int) -> bytes:
    return b"\0" * (-n % 4)


def _entry(ino: int, name: str, mode: int, data: bytes = b"") -> bytes:
    raw = name.encode() + b"\0"
    fields = (ino, mode, 0, 0, 1 if mode & S_IFREG else 2, 0, len(data),
              0, 0, 0, 0, len(raw), 0)
    header = MAGIC + b"".join(b"%08X" % f for f in fields)
    return header + raw + _pad4(len(header) + len(raw)) + data + _pad4(len(data))


def _parents(names) -> list[str]:
    dirs = set()
    for name in names:
        dirs.update(str(p) for p in PurePosixPath(name).parents if str(p) != ".")
    return sorted(dirs)


def build_newc(files: dict[str, tuple[bytes, int]]) -> bytes:
    """Archive {path: (content, permission bits)}; parent directories are
    added so the kernel can create files in directories it lacks."""
    for name in files:
        _check(name)
    out, ino = [], 1
    for d in _parents(files):
        out.append(_entry(ino, d, S_IFDIR | 0o755))
        ino += 1
    for name in sorted(files):
        data, perm = files[name]
        out.append(_entry(ino, name, S_IFREG | perm, data))
        ino += 1
    out.append(_entry(0, "TRAILER!!!", 0))
    return b"".join(out)


def _take(stream: BinaryIO, n: int, keep: bool = True) -> bytes:
    """Next `n` bytes; skipped in bounded chunks when not kept."""
    out = []
    while n:
        data = stream.read(min(n, 1 << 20))
        if not data:
            raise ValueError("truncated cpio archive")
        n -= len(data)
        if keep:
            out.append(data)
    return b"".join(out)


def _header(stream: BinaryIO) -> tuple[str, int, int]:
    """Name, mode and data size of the next entry."""
    raw = _take(stream, HEADER)
    if not _HEADER_RE.match(raw):
        raise ValueError("not a cpio newc archive")
    fields = [int(raw[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
    if not 0 < fields[11] <= 4096:
        raise ValueError("cpio entry with an unreasonable name length")
    name = _take(stream, fields[11] + (-(HEADER + fields[11]) % 4))[:fields[11] - 1]
    return name.decode("utf-8", "replace"), fields[1], fields[6]


def scan_newc(stream: BinaryIO, wanted: set[str], listed: re.Pattern = _NOTHING,
              max_size: int = 1 << 20, max_total: int = 2 << 30,
              max_entries: int = 500_000) -> tuple[dict[str, int], dict[str, bytes]]:
    """Walk the first archive of `stream`: modes of the entries that are
    `wanted` or match `listed`, and content of the `wanted` regular files
    (never of a link or a device). The archive is untrusted: only those
    names are kept, and its entry count and total size are capped."""
    modes, files, total = {}, {}, 0
    for _ in range(max_entries):
        name, mode, size = _header(stream)
        if name == "TRAILER!!!":
            return modes, files
        total += HEADER + size
        if total > max_total:
            break
        if name in wanted or listed.match(name):
            modes[name] = mode
        keep = name in wanted and mode & S_IFMT == S_IFREG and size <= max_size
        data = _take(stream, size + (-size % 4), keep)
        if keep:
            files[name] = data[:size]
    raise ValueError("cpio archive too large")
