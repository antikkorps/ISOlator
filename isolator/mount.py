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


class MountError(Exception):
    pass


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


def data_partition(device: str, run: Runner = _run) -> tuple[str, str | None] | None:
    """The disk's MULTIBOOT partition, or None if the disk was never prepared."""
    return find_data_partition(run("lsblk", "-J", "-o", "NAME,LABEL,FSTYPE,MOUNTPOINTS", device))


def _lookup(device: str, run: Runner) -> tuple[str, str | None]:
    found = data_partition(device, run)
    if found is None:
        raise MountError(f"{device} has no {LABEL_DATA} partition: prepare it first")
    return found


def ensure_mounted(device: str, run: Runner = _run) -> str:
    """Mount point of the disk's MULTIBOOT partition, mounting it if needed."""
    name, mountpoint = _lookup(device, run)
    if mountpoint:
        return mountpoint
    run("udisksctl", "mount", "-b", f"/dev/{name}")
    _, mountpoint = _lookup(device, run)
    if not mountpoint:
        raise MountError(f"/dev/{name} could not be mounted")
    return mountpoint


def unmount(device: str, run: Runner = _run) -> None:
    """Unmount the MULTIBOOT partition so the disk can be unplugged safely."""
    name, mountpoint = _lookup(device, run)
    if mountpoint:
        run("udisksctl", "unmount", "-b", f"/dev/{name}")
