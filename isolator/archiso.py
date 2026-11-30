"""Boot profile for archiso images that ship no loopback.cfg (EndeavourOS):
their only UEFI menu is systemd-boot's, so the entry is rebuilt from it."""
from __future__ import annotations

import re
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Callable

from isolator import addon as addons
from isolator.iso9660 import Iso
from isolator.profile_base import SAFE_ARG, Result, grub_path, readable_name

# How the image finds itself on a CD or a raw USB copy; replaced by the
# loop-mount arguments below.
_LOCATORS = ("archisosearchuuid=", "archisosearchfilename=", "archisolabel=", "archisodevice=",
             "img_dev=", "img_loop=", "img_label=", "img_flags=")
# archiso_loop_mnt: mount this partition, then loop that file of it.
_LOOP_ARGS = "img_dev=/dev/disk/by-label/$isolabel img_loop=$iso"


def _default_entry(iso: Iso) -> dict[str, list[str]]:
    """Fields of the systemd-boot entry the ISO boots by default; {} if none."""
    try:
        names = sorted(n for n in iso.list_dir("loader/entries") if n.endswith(".conf"))
    except NotADirectoryError:
        return {}
    conf = iso.read("loader/loader.conf") if iso.has("loader/loader.conf") else ""
    default = re.search(r"^default[ \t]+(\S+)", conf, re.M)
    # `default` is a glob in systemd-boot, with or without the .conf suffix.
    chosen = [n for n in names if default and fnmatchcase(n.removesuffix(".conf"),
                                                           default.group(1).removesuffix(".conf"))]
    names = chosen or names
    fields: dict[str, list[str]] = {}
    for line in iso.read(f"loader/entries/{names[0]}").splitlines() if names else []:
        parts = line.split(None, 1)
        if len(parts) == 2 and not parts[0].startswith("#"):
            fields.setdefault(parts[0], []).append(parts[1].strip())
    return fields


def _kernel_args(options: list[str]) -> str:
    args = [a for a in options if not a.startswith(_LOCATORS)]
    for a in args:
        if not SAFE_ARG.match(a):
            raise ValueError(f"unsafe kernel argument in the ISO's menu: {a!r}")
    return " ".join([_LOOP_ARGS, *args])


def archiso(iso: Iso, rel: str, build_archiso_addon: Callable = addons.build_archiso_addon, **_) -> Result | None:
    """archiso live image booted through its own loop-mount hook, with an
    extra initrd bringing the exfat module."""
    try:
        entry = _default_entry(iso)
        options = " ".join(entry.get("options", [])).split()
        # The last one wins, as in the initrd's own parsing.
        basedir = next((a.partition("=")[2] for a in reversed(options) if a.startswith("archisobasedir=")), "")
        if not basedir or "linux" not in entry:
            return None
        if build_archiso_addon is addons.build_archiso_addon and addons.missing_tools():
            return Result(refusal=f"missing host tools: {', '.join(addons.missing_tools())}")
        args = _kernel_args(options)
        kernel = grub_path(iso, entry["linux"][0])
        initrds = [grub_path(iso, i) for i in entry.get("initrd", [])]
        if not initrds:
            raise ValueError("no initrd in the ISO's boot entry")
        # The last initrd is the main one; earlier ones are microcode.
        addon = build_archiso_addon(iso, initrds[-1], grub_path(iso, f"{basedir}/x86_64/airootfs.sfs"))
    except (ValueError, OSError, addons.AddonError) as err:
        return Result(refusal=f"archiso: {err}")
    return Result(
        title=f"{readable_name(Path(rel).name)} - live", css_class="arch",
        body=(f"    linux  (loop)/{kernel} {args}\n"
              f"    initrd {' '.join(f'(loop)/{i}' for i in initrds)} $addon\n"),
        addon=addon)
