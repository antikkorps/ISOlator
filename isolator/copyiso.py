"""Copy ISO files onto the MULTIBOOT partition under names GRUB can use.

gen-menu.py skips any ISO whose path fails SAFE_PATH, so the name is made
safe at copy time rather than leaving the user with an ISO that never
shows up in the menu.
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from typing import Callable

from isolator.profile_base import SAFE_PATH

CHUNK = 4 * 1024 * 1024
# exFAT allocation and directory entries: keep a little room beyond the size.
SPACE_MARGIN = 16 * 1024 * 1024


class CopyError(ValueError):
    pass


def safe_name(name: str) -> str:
    """ISO file name reduced to SAFE_PATH characters, with a .iso extension."""
    # Adding the extension would also rename SHA256SUMS and friends into
    # unbootable ".iso" files: only ISO images are copied.
    if not name.lower().endswith(".iso"):
        raise CopyError(f"'{name}' is not an .iso file")
    stem = name[:-4]
    ascii_stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    cleaned = re.sub(r"[^A-Za-z0-9._+-]", "", re.sub(r"\s+", "-", ascii_stem))
    # A leading "." hides the file, a leading "-" reads as an option.
    cleaned = cleaned.lstrip(".-")
    if not cleaned:
        raise CopyError(f"cannot make a usable file name from '{name}': rename it first")
    return cleaned + ".iso"


def safe_dir(rel: str) -> str:
    """Destination directory, relative to the partition, checked against SAFE_PATH."""
    parts = [p for p in rel.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise CopyError(f"'{rel}': '.' and '..' are not allowed")
    joined = "/".join(parts)
    if joined and not SAFE_PATH.match(joined):
        raise CopyError(f"'{rel}': use only A-Z a-z 0-9 . _ + - and /")
    return joined


def plan_copy(src: Path, root: Path, subdir: str, free: int) -> Path:
    """Destination of `src`, or CopyError if it exists or does not fit."""
    dest = root / safe_dir(subdir) / safe_name(src.name)
    if dest.exists():
        raise CopyError(f"{dest} already exists: it is never overwritten")
    if src.stat().st_size + SPACE_MARGIN > free:
        raise CopyError(f"not enough space on {root} for {src.name}")
    return dest


def copy_iso(src: Path, dest: Path, progress: Callable[[int], None],
             chunk: int = CHUNK) -> None:
    """Copy through a .part file, so an interrupted copy never looks complete."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    # dest does not exist, so a .part beside it is a crashed copy of ours.
    part.unlink(missing_ok=True)
    try:
        with open(src, "rb") as fin, open(part, "xb") as fout:
            done = 0
            while block := fin.read(chunk):
                fout.write(block)
                done += len(block)
                progress(done)
            fout.flush()
            os.fsync(fout.fileno())
        os.rename(part, dest)
    except BaseException:           # Ctrl-C mid-copy too
        part.unlink(missing_ok=True)
        raise
