"""Build the extra initrd that lets debian-installer use an ISO on exFAT.

The installer of a CD/DVD image only looks for a physical medium, and its
initrd has neither the loop nor the exfat module. The add-on brings:

- both modules, taken from the linux-image package of the ISO itself, so
  they always match the kernel they are loaded with;
- a script mounting the partition on /hd-media and the ISO on /cdrom, the
  layout of Debian's own hd-media installer (di-mount-iso.sh);
- the ISO's own cdrom-detect, patched in one exact place to run that script
  and to stop scanning once /cdrom is mounted. An unknown cdrom-detect is
  refused rather than half-patched.

Pure Python: no host tool, nothing unpacked on disk.
"""
from __future__ import annotations

import gzip
import re
import zlib
from pathlib import Path

from isolator.addon import AddonError
from isolator.casper import SAFE_VERSION, PatchError
from isolator.cpio import S_IFDIR, S_IFMT, build_newc, scan_newc
from isolator.deb import data_files
from isolator.iso9660 import Iso

POSTINST = "var/lib/dpkg/info/cdrom-detect.postinst"
MOUNT_SCRIPT = "usr/lib/isolator/mount-iso"
SCRIPT_SOURCE = Path(__file__).with_name("di-mount-iso.sh")
POOLS = ("pool/main/l/linux-signed-amd64", "pool/main/l/linux")
WANTED = ("kernel/fs/exfat/exfat.ko", "kernel/drivers/block/loop.ko")
COMPRESSIONS = ("", ".xz", ".zst", ".gz")

_MODULES_DIR = re.compile(r"^(?:usr/)?lib/modules/([^/]+)\Z")
_SCAN_LOOP = re.compile(r"^while true; do\n", re.M)
_HOOKED_LOOP = f"/{MOUNT_SCRIPT} || true\nwhile ! mount | grep -q 'on /cdrom'; do\n"


def patch_cdrom_detect(text: str) -> str:
    """Run the mount script right before the media scan; the scan loop then
    only runs if nothing got mounted, and the rest of the script (suite
    detection, follow-up components) runs unchanged."""
    text, count = _SCAN_LOOP.subn(_HOOKED_LOOP, text)
    if count != 1:
        raise PatchError(f"cdrom-detect: cannot hook the media scan ({count} matches, expected 1)")
    return text


def modules_dir(modes: dict[str, int]) -> str:
    """Path of the single kernel's module directory, as the initrd records
    it: the add-on must use the real path, not one through a /lib symlink."""
    found = [m for m in map(_MODULES_DIR.match, modes) if m]
    if len(found) != 1:
        raise ValueError(f"expected one kernel in the initrd, found {[m.group(1) for m in found]}")
    path, version = found[0].group(0), found[0].group(1)
    if not SAFE_VERSION.match(version) or modes[path] & S_IFMT != S_IFDIR:
        raise ValueError(f"unexpected kernel directory {version!r}")
    return path


def _kernel_deb(iso: Iso, version: str) -> str:
    names = (f"linux-image-{version}_", f"linux-image-{version}-unsigned_")
    for pool in POOLS:
        try:
            debs = sorted(n for n in iso.list_dir(pool) if n.startswith(names) and n.endswith(".deb"))
        except NotADirectoryError:
            continue
        if debs:
            return f"{pool}/{debs[0]}"
    raise AddonError(f"no linux-image package for kernel {version} in the ISO")


def _modules(iso: Iso, version: str) -> dict[str, bytes]:
    """{path under the module directory: content} of the wanted modules."""
    marker = f"/lib/modules/{version}/"
    accepted = {w + c for w in WANTED for c in COMPRESSIONS}

    def select(name: str) -> str | None:
        rel = name.partition(marker)[2]
        return rel if rel in accepted else None

    deb = _kernel_deb(iso, version)
    found = data_files(iso.open(deb), select, len(WANTED))
    missing = [w for w in WANTED if not any(rel.startswith(w) for rel in found)]
    if missing:
        raise AddonError(f"{', '.join(missing)} not found in {deb!r}")
    return found


def build_di_addon(iso: Iso, initrd: str) -> bytes:
    """cpio archive to load after `initrd`, the installer initrd of the ISO."""
    try:
        with gzip.open(iso.open(initrd)) as stream:
            modes, files = scan_newc(stream, {POSTINST}, _MODULES_DIR)
    except (OSError, EOFError, zlib.error) as err:
        raise AddonError(f"unreadable installer initrd: {err}") from None
    if POSTINST not in files:
        raise AddonError("cdrom-detect not found in the installer initrd")
    mods = modules_dir(modes)
    out = {f"{mods}/{rel}": (data, 0o644)
           for rel, data in _modules(iso, mods.rsplit("/", 1)[1]).items()}
    out[POSTINST] = (patch_cdrom_detect(files[POSTINST].decode()).encode(), 0o755)
    out[MOUNT_SCRIPT] = (SCRIPT_SOURCE.read_bytes(), 0o755)
    return build_newc(out)
