"""Build the extra initrd that lets a casper or dracut live ISO boot from exFAT.

Everything comes from the ISO itself (its initrd scripts, its kernel's exfat
module), so the add-on always matches the kernel it is loaded with. Runs
unprivileged: the ISO is read in place, nothing is mounted.

Host tools, all Debian packages: unmkinitramfs (initramfs-tools-core),
unsquashfs (squashfs-tools), depmod (kmod).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from isolator.casper import (MODULES, changed_files, find_initrd_root, kernel_version,
                          patch_helpers, safe_path, snapshot)
from isolator.cpio import build_newc
from isolator.iso9660 import Iso

TOOLS = ("unmkinitramfs", "unsquashfs", "depmod")
DRACUT_MARKER = "usr/sbin/iso-scan"
ARCHISO_MARKER = "hooks/archiso_loop_mnt"
_MKNOD = re.compile(r"^cpio: .*: Cannot mknod: Operation not permitted\Z")


class AddonError(Exception):
    pass


def _run(*cmd: str) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise AddonError(f"{cmd[0]} failed: {res.stderr.strip()[-500:]}")


def only_device_nodes_failed(stderr: str) -> bool:
    """True when unmkinitramfs failed for the sole reason that cpio, being
    unprivileged, could not create the initrd's device nodes (dracut ships
    some): every other file was extracted, and no node is ever needed here."""
    lines = [line for line in stderr.splitlines() if line.strip()]
    return (len(lines) > 1 and lines[-1] == "unmkinitramfs: cpio failed"
            and all(_MKNOD.match(line) for line in lines[:-1]))


def _unpack(raw: Path, dest: Path) -> None:
    # LC_ALL=C: the error messages are matched above.
    res = subprocess.run(["unmkinitramfs", str(raw), str(dest)], capture_output=True, text=True,
                         env={**os.environ, "LC_ALL": "C"})
    if res.returncode != 0 and not only_device_nodes_failed(res.stderr):
        raise AddonError(f"unmkinitramfs failed: {res.stderr.strip()[-500:]}")


def missing_tools() -> list[str]:
    return [t for t in TOOLS if shutil.which(t) is None]


def casper_file(iso: Iso, prefix: str) -> str:
    """casper/initrd, initrd.lz, initrd.gz... depending on the release."""
    names = sorted(n for n in iso.list_dir("casper") if n.lower().startswith(prefix))
    if not names:
        raise AddonError(f"no casper/{prefix}* in the ISO")
    return f"casper/{names[0]}"


def _squashfs_candidates(iso: Iso) -> list[str]:
    # filesystem (Mint, older Ubuntu) and minimal (Ubuntu 23.10+) hold the kernel modules.
    names = [n for n in iso.list_dir("casper") if n.endswith(".squashfs")]
    preferred = [n for n in ("filesystem.squashfs", "minimal.squashfs") if n in names]
    return [f"casper/{n}" for n in preferred]


def _extract_exfat(iso: Iso, squashfs: list[str], version: str, dest: Path) -> Path:
    inner = f"{MODULES}/{version}/kernel/fs/exfat"
    errors = []
    for sq in squashfs:
        out = dest / sq.replace("/", "_")
        try:
            # A squashfs without the path may make unsquashfs fail: try the next one.
            _run("unsquashfs", "-q", "-n", "-o", str(iso.offset(sq)), "-d", str(out),
                 str(iso.path), inner)
            folder = safe_path(out, inner)
        except (AddonError, ValueError) as err:
            errors.append(f"{sq}: {err}")
            continue
        found = sorted(p for p in folder.glob("exfat.ko*") if p.is_file() and not p.is_symlink()) \
            if folder.is_dir() else []
        if found:
            return found[0]
    raise AddonError(f"exfat module for kernel {version} not found in the ISO {errors or ''}")


def _initrd_tree(iso: Iso, initrd: str, marker: str, work: Path) -> Path:
    raw = work / "initrd.img"
    iso.extract(initrd, raw)
    _unpack(raw, work / "unpacked")
    return find_initrd_root(work / "unpacked", marker)


def adopt_modules(unpacked: Path, root: Path, version: str) -> None:
    """mkinitcpio keeps the kernel modules in an uncompressed first archive
    and their indexes in the main one: bring the modules next to the indexes
    so depmod sees the whole set. Nothing is done when `root` has its own."""
    target = safe_path(root, f"{MODULES}/{version}/kernel")
    # Only between the directories unmkinitramfs made for each archive: in a
    # single-archive initrd the "siblings" would be the ISO's own directories,
    # and a symlink among them could point at host files.
    if target.exists() or root.parent != unpacked:
        return
    for other in sorted(p for p in unpacked.iterdir()
                        if p.is_dir() and not p.is_symlink() and p != root):
        try:
            source = safe_path(other, f"{MODULES}/{version}/kernel")
        except ValueError:
            continue
        if source.is_dir():
            source.rename(target)
            return


def _exfat_files(iso: Iso, root: Path, squashfs: list[str], work: Path) -> dict[str, tuple[bytes, int]]:
    """The exfat module of the initrd's kernel, plus the modules.* indexes
    that depmod changed once it was added to the unpacked initrd."""
    version = kernel_version(root)
    mods = safe_path(root, f"{MODULES}/{version}")
    module = _extract_exfat(iso, squashfs, version, work)
    before = snapshot(mods)
    target = safe_path(mods, f"kernel/fs/exfat/{module.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(module, target, follow_symlinks=False)
    _run("depmod", "-b", str(root), version)
    files = {f"{MODULES}/{version}/{n}": ((mods / n).read_bytes(), 0o644)
             for n in changed_files(mods, before)}
    files[f"{MODULES}/{version}/kernel/fs/exfat/{module.name}"] = (module.read_bytes(), 0o644)
    return files


def build_casper_addon(iso: Iso) -> bytes:
    """cpio archive to load after the ISO's own initrd."""
    with tempfile.TemporaryDirectory(prefix="isolator-") as tmp:
        work = Path(tmp)
        root = _initrd_tree(iso, casper_file(iso, "initrd"), "scripts/casper-helpers", work)
        files = _exfat_files(iso, root, _squashfs_candidates(iso), work)
        helpers = patch_helpers(safe_path(root, "scripts/casper-helpers").read_text())
        files["scripts/casper-helpers"] = (helpers.encode(), 0o755)
        return build_newc(files)


def build_dracut_addon(iso: Iso, initrd: str, squashfs: str) -> bytes:
    """For a dracut live initrd that already scans for its ISO
    (iso-scan/filename=) but lacks the exfat module: the module is enough,
    dracut mounts with `-t auto` and the kernel loads it on demand."""
    with tempfile.TemporaryDirectory(prefix="isolator-") as tmp:
        work = Path(tmp)
        root = _initrd_tree(iso, initrd, DRACUT_MARKER, work)
        return build_newc(_exfat_files(iso, root, [squashfs], work))


def build_archiso_addon(iso: Iso, initrd: str, squashfs: str) -> bytes:
    """For an archiso (mkinitcpio) initrd: its archiso_loop_mnt hook mounts
    the partition and loops the ISO (img_dev=, img_loop=), but the initrd
    has no exfat module."""
    with tempfile.TemporaryDirectory(prefix="isolator-") as tmp:
        work = Path(tmp)
        root = _initrd_tree(iso, initrd, ARCHISO_MARKER, work)
        adopt_modules(work / "unpacked", root, kernel_version(root))
        return build_newc(_exfat_files(iso, root, [squashfs], work))
