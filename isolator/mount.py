"""Find and mount the MULTIBOOT partition of a prepared disk, without sudo.

udisksctl mounts it as the desktop would (under /media/$USER) through
polkit. Its messages are translated, so the mount point is read back from
lsblk rather than parsed from what udisksctl prints.
"""
from __future__ import annotations

import json
import subprocess
from typing import Callable

LABEL_DATA = "MULTIBOOT"

Runner = Callable[..., str]


def _run(*argv: str) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout


def find_data_partition(lsblk_json: str) -> tuple[str, str | None] | None:
    """(partition name, mount point or None) of the exFAT MULTIBOOT partition."""
    for disk in json.loads(lsblk_json)["blockdevices"]:
        for part in disk.get("children") or []:
            if part.get("label") == LABEL_DATA and part.get("fstype") == "exfat":
                mounted = [m for m in part.get("mountpoints") or [] if m]
                return part["name"], (mounted[0] if mounted else None)
    return None


def _lookup(device: str, run: Runner) -> tuple[str, str | None]:
    out = run("lsblk", "-J", "-o", "NAME,LABEL,FSTYPE,MOUNTPOINTS", device)
    found = find_data_partition(out)
    if found is None:
        raise LookupError(f"{device} has no {LABEL_DATA} partition: prepare it first")
    return found


def ensure_mounted(device: str, run: Runner = _run) -> str:
    """Mount point of the disk's MULTIBOOT partition, mounting it if needed."""
    name, mountpoint = _lookup(device, run)
    if mountpoint:
        return mountpoint
    run("udisksctl", "mount", "-b", f"/dev/{name}")
    _, mountpoint = _lookup(device, run)
    if not mountpoint:
        raise LookupError(f"/dev/{name} could not be mounted")
    return mountpoint
