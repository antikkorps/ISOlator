"""Identify a block device and decide whether ISOlator may touch it.

Same guard rails as install-multiboot.sh: the caller must name the disk's
serial, because sda/sdb can be renumbered and two disks of the same model
often have near-identical serials.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DiskInfo:
    name: str
    serial: str
    tran: str
    holds_root: bool
    rdev: tuple[int, int]


@dataclass(frozen=True)
class Candidate:
    """A whole disk offered to the user, with the reason it is refused if any."""
    name: str
    serial: str
    model: str
    size: int                       # bytes
    refusal: str | None
    in_use: tuple[str, ...] = ()    # mount points and swap that erasing would break

    @property
    def path(self) -> str:
        return f"/dev/{self.name}"


def _bus_refusal(name: str, tran: str, holds_root: bool) -> str | None:
    if tran != "usb":
        return f"{name} is not a USB disk ({tran or 'unknown bus'})"
    if holds_root:
        return f"{name} holds the running system"
    return None


def check_disk(info: DiskInfo, expected_serial: str) -> str | None:
    """Return why the disk must not be used, or None if it is acceptable."""
    if not expected_serial or info.serial != expected_serial:
        return f"{info.name} has serial '{info.serial}', expected '{expected_serial}'"
    return _bus_refusal(info.name, info.tran, info.holds_root)


# A prepared ISOlator disk is normally mounted: that is not worth a warning.
ISOLATOR_LABELS = ("MULTIBOOT", "MBOOT-EFI")


def _in_use(dev: dict) -> list[str]:
    """Mount points of the device and of everything under it (partitions, LVM...)."""
    found = []
    if dev.get("label") not in ISOLATOR_LABELS:
        found += [m for m in dev.get("mountpoints") or [] if m]
    for child in dev.get("children") or []:
        found += _in_use(child)
    return found


def _candidate(dev: dict, root: set[str]) -> Candidate:
    # Every space removed, as install-multiboot.sh does with `tr -d ' '`.
    name, serial = dev["name"], (dev.get("serial") or "").replace(" ", "")
    refusal = _bus_refusal(name, dev.get("tran") or "", name in root)
    # The installer names the disk by its serial: without one it cannot be guarded.
    if refusal is None and not serial:
        refusal = f"{name} reports no serial number"
    if refusal is None and not dev.get("size"):
        refusal = f"{name} has no medium (empty card reader?)"
    return Candidate(name, serial, (dev.get("model") or "").strip(),
                     int(dev.get("size") or 0), refusal, tuple(_in_use(dev)))


def parse_candidates(lsblk_json: str, root: set[str]) -> list[Candidate]:
    """Whole disks from `lsblk -J -b`; loop devices and drives are left out."""
    devs = json.loads(lsblk_json)["blockdevices"]
    return [_candidate(d, root) for d in devs if d.get("type") == "disk"]


def _run(*argv: str) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout


def root_names(raw: str) -> set[str]:
    """Names from `lsblk -nrso NAME`: raw mode, no tree-drawing prefixes."""
    return set(raw.split())


def _root_disks() -> set[str]:
    # --nofsroot: btrfs subvolumes otherwise come out as /dev/sda2[/@].
    source = _run("findmnt", "-nvo", "SOURCE", "/").strip()
    return root_names(_run("lsblk", "-nrso", "NAME", source))


def parse_disk(lsblk_json: str, root: set[str]) -> DiskInfo:
    dev = json.loads(lsblk_json)["blockdevices"][0]
    major, minor = dev["maj:min"].split(":")
    return DiskInfo(name=dev["name"], serial=(dev.get("serial") or "").strip(),
                    tran=dev.get("tran") or "", holds_root=dev["name"] in root,
                    rdev=(int(major), int(minor)))


def read_disk(device: Path) -> DiskInfo:
    out = _run("lsblk", "-J", "-d", "-o", "NAME,SERIAL,TRAN,MAJ:MIN", str(device))
    return parse_disk(out, _root_disks())


def list_candidates() -> list[Candidate]:
    # -b: sizes in bytes, independent of the locale ("119,2G" in French).
    # No -d: the partitions are needed to tell which ones are mounted.
    out = _run("lsblk", "-J", "-b", "-o", "NAME,SERIAL,TRAN,SIZE,MODEL,TYPE,LABEL,MOUNTPOINTS")
    return parse_candidates(out, _root_disks())
