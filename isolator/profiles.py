"""Boot profiles: recognise an ISO by its content and write its GRUB entry.

Each profile returns None when the ISO is not of its family, otherwise a
Result, possibly with a refusal (recognised but not bootable from exFAT).
"""
from __future__ import annotations

import configparser
import re
from pathlib import Path
from typing import Callable

from isolator import addon as addons
from isolator.addon import AddonError, build_casper_addon, casper_file, missing_tools
from isolator.archiso import archiso
from isolator.casper import PatchError
from isolator.debian import debian_installer, live_boot
from isolator.iso9660 import Iso
# Re-exported: the whitelists and Result are imported from here elsewhere.
from isolator.profile_base import (SAFE_ARG, SAFE_CLASS, SAFE_PATH, Result,  # noqa: F401
                                   grub_path, menu_args, own_menu, readable_name)

def anaconda(iso: Iso, rel: str, **_) -> Result | None:
    """Anaconda installers: Rocky, Alma, RHEL, CentOS Stream, Fedora Server."""
    if not (iso.has(".treeinfo") and iso.has("images/pxeboot/vmlinuz")):
        return None
    ti = configparser.ConfigParser(interpolation=None, strict=False)
    ti.read_string(iso.read(".treeinfo"))
    name = (ti.get("release", "name", fallback="") + " " + ti.get("release", "version", fallback="")).strip() \
        or ti.get("general", "name", fallback="") or readable_name(Path(rel).name)
    family = (ti.get("release", "short", fallback="") or ti.get("general", "family", fallback="")).lower().split()
    css = family[0] if family and SAFE_CLASS.match(family[0]) else "redhat"
    try:
        k, i = grub_path(iso, "images/pxeboot/vmlinuz"), grub_path(iso, "images/pxeboot/initrd.img")
    except (ValueError, FileNotFoundError) as err:
        return Result(refusal=f"anaconda: {err}")
    return Result(
        title=f"{name} - install", css_class=css, category="install",
        body=(f"    linux  (loop)/{k} inst.stage2=hd:LABEL=$isolabel:$iso inst.repo=hd:LABEL=$isolabel:$iso quiet\n"
              f"    initrd (loop)/{i}\n"))


def fedora_live(iso: Iso, rel: str, **_) -> Result | None:
    """Fedora Live (dracut dmsquash-live); two layouts depending on the release."""
    if not iso.has("LiveOS/squashfs.img"):
        return None
    for k, i in (("boot/x86_64/loader/linux", "boot/x86_64/loader/initrd"),
                 ("images/pxeboot/vmlinuz", "images/pxeboot/initrd.img")):
        if iso.has(k) and iso.has(i):
            break
    else:
        return Result(refusal="dracut live image but no kernel found")
    label = iso.label()
    if not SAFE_PATH.match(label):
        return Result(refusal=f"unexpected volume label: {label!r}")
    try:
        k, i = grub_path(iso, k), grub_path(iso, i)
    except ValueError as err:
        return Result(refusal=f"dracut live: {err}")
    return Result(
        title=f"{readable_name(Path(rel).name)} - live", css_class="fedora",
        body=(f"    linux  (loop)/{k} root=live:CDLABEL={label} rd.live.image iso-scan/filename=$iso quiet rhgb\n"
              f"    initrd (loop)/{i}\n"))


def casper(iso: Iso, rel: str, build_addon: Callable[[Iso], bytes] = build_casper_addon, **_) -> Result | None:
    """Ubuntu, Mint and derivatives: booted with an extra initrd adding exFAT."""
    if not iso.has("casper/vmlinuz"):
        return None
    if build_addon is build_casper_addon and missing_tools():
        return Result(refusal=f"missing host tools: {', '.join(missing_tools())}")
    try:
        args = menu_args(own_menu(iso))
        kernel = grub_path(iso, "casper/vmlinuz")
        initrd = grub_path(iso, casper_file(iso, "initrd"))
        addon = build_addon(iso)
    except (ValueError, FileNotFoundError, AddonError, PatchError) as err:
        return Result(refusal=f"casper: {err}")
    return Result(
        title=f"{readable_name(Path(rel).name)} - live", css_class="ubuntu",
        body=(f"    linux  (loop)/{kernel} {args}\n"
              f"    initrd (loop)/{initrd} $addon\n"),
        addon=addon)


_FIRST_LINUX = re.compile(r"^[ \t]*linux[ \t]+/(\S+)(.*)$", re.M)


def _dracut_entry(cfg: str) -> tuple[str, str, str] | None:
    """Kernel, initrd and squashfs of the menu's first entry when it is a
    dracut live image in a directory, else None. All three are read from
    that one entry: mixing entries would pair a kernel with foreign modules."""
    linux = _FIRST_LINUX.search(cfg)
    live_dir = re.search(r"\brd\.live\.dir=/(\S+)", linux.group(2)) if linux else None
    if not live_dir:
        return None
    initrd = re.search(r"^[ \t]*initrd[ \t]+/(\S+)", cfg[linux.end():], re.M)
    if not initrd:
        raise ValueError("no initrd line in the ISO's GRUB menu")
    image = re.search(r"\brd\.live\.squashimg=(\S+)", linux.group(2))
    squashfs = f"{live_dir.group(1)}/{image.group(1) if image else 'squashfs.img'}"
    return linux.group(1), initrd.group(1), squashfs


def dracut_dir_live(iso: Iso, rel: str, build_dracut_addon: Callable = addons.build_dracut_addon, **_) -> Result | None:
    """Pop!_OS 26.04+: a dracut live image kept in a directory of the ISO
    (rd.live.dir=). Its initrd finds the ISO itself but cannot read exFAT."""
    try:
        cfg = own_menu(iso)
        entry = _dracut_entry(cfg)
        if entry is None:
            return None
        if build_dracut_addon is addons.build_dracut_addon and missing_tools():
            return Result(refusal=f"missing host tools: {', '.join(missing_tools())}")
        kernel, initrd, squashfs = (grub_path(iso, p) for p in entry)
        args = menu_args(cfg)
        addon = build_dracut_addon(iso, initrd, squashfs)
    except (ValueError, OSError, AddonError) as err:
        return Result(refusal=f"dracut live: {err}")
    return Result(
        title=f"{readable_name(Path(rel).name)} - live", css_class="pop",
        body=(f"    linux  (loop)/{kernel} {args}\n"
              f"    initrd (loop)/{initrd} $addon\n"),
        addon=addon)


def _refuse(signature: tuple[str, ...], reason: str):
    def profile(iso: Iso, rel: str, **_) -> Result | None:
        return Result(refusal=reason) if any(iso.has(s) for s in signature) else None
    return profile


def loopback(iso: Iso, rel: str, **_) -> Result | None:
    """loopback.cfg convention (Arch, CachyOS, Manjaro, Kali...): the ISO
    brings its own menu. Last, since casper ISOs also ship one."""
    if not iso.has("boot/grub/loopback.cfg"):
        return None
    try:
        cfg = grub_path(iso, "boot/grub/loopback.cfg")
    except ValueError as err:
        return Result(refusal=f"loopback.cfg: {err}")
    return Result(
        title=f"{readable_name(Path(rel).name)} - live (ISO menu)",
        css_class="arch" if iso.has("arch/boot/x86_64") else "linux",
        body=("    set iso_path=$iso\n    export iso_path\n    set root=(loop)\n"
              f"    configfile /{cfg}\n"))


# Order matters: most specific first.
PROFILES = [
    anaconda, fedora_live, casper, debian_installer, live_boot, dracut_dir_live,
    _refuse(("sources/install.wim", "sources/install.esd"), "Windows: not bootable through GRUB loopback"),
    loopback,
    # After loopback: an archiso that brings its own GRUB menu keeps using it.
    archiso,
]


def detect(iso: Iso, rel: str, **options) -> Result | None:
    for profile in PROFILES:
        result = profile(iso, rel, **options)
        if result is not None:
            return result
    return None
