"""Boot profiles of the Debian family: debian-installer and live-boot."""
from __future__ import annotations

from pathlib import Path

from isolator import dinstaller
from isolator.addon import AddonError
from isolator.casper import PatchError
from isolator.iso9660 import Iso
from isolator.profile_base import ISO_SCAN, Result, grub_path, menu_args, own_menu, readable_name

# Graphical installer first, as on Debian's own menu.
INSTALLER_INITRDS = ("install.amd/gtk/initrd.gz", "install.amd/initrd.gz")


def debian_installer(iso: Iso, rel: str, build_di_addon=dinstaller.build_di_addon, **_) -> Result | None:
    """Debian netinst/CD/DVD: booted with an extra initrd that mounts the
    ISO from exFAT before the installer looks for a CD."""
    if not iso.has("install.amd/vmlinuz"):
        return None
    try:
        initrd = next((p for p in INSTALLER_INITRDS if iso.has(p)), None)
        if initrd is None:
            raise FileNotFoundError("no install.amd/initrd.gz in the ISO")
        kernel, initrd_name = grub_path(iso, "install.amd/vmlinuz"), grub_path(iso, initrd)
        addon = build_di_addon(iso, initrd)
    except (ValueError, FileNotFoundError, AddonError, PatchError) as err:
        return Result(refusal=f"debian-installer: {err}")
    return Result(
        title=f"{readable_name(Path(rel).name)} - install", css_class="debian", category="install",
        # The ISO path goes before "---": the installer copies what follows
        # it to the kernel command line of the installed system.
        body=(f"    linux  (loop)/{kernel} {ISO_SCAN} vga=788 --- quiet\n"
              f"    initrd (loop)/{initrd_name} $addon\n"),
        addon=addon)


def _live_pair(iso: Iso) -> tuple[str, str] | None:
    """Kernel and initrd of the same version: live/vmlinuz + initrd.img, or
    vmlinuz-<version> + initrd.img-<version>. None when there is no kernel."""
    try:
        names = iso.list_dir("live")
    except NotADirectoryError:
        return None
    kernels = sorted(n for n in names if n.startswith("vmlinuz"))
    if not kernels:
        return None
    for kernel in kernels:
        initrd = "initrd.img" + kernel.removeprefix("vmlinuz")
        if initrd in names:
            return grub_path(iso, f"live/{kernel}"), grub_path(iso, f"live/{initrd}")
    raise FileNotFoundError(f"no initrd.img matching live/{kernels[0]!r}")


def live_boot(iso: Iso, rel: str, **_) -> Result | None:
    """Debian Live and other live-boot images: no add-on, the initrd reads
    exFAT itself and loop-mounts the ISO named by findiso=."""
    try:
        pair = _live_pair(iso)
        if pair is None:
            return None
        kernel, initrd = pair
        args = menu_args(own_menu(iso), "findiso")
    except (ValueError, FileNotFoundError) as err:
        return Result(refusal=f"live-boot: {err}")
    return Result(
        title=f"{readable_name(Path(rel).name)} - live", css_class="debian",
        body=(f"    linux  (loop)/{kernel} {args}\n"
              f"    initrd (loop)/{initrd}\n"))
