"""What every boot profile shares: the result type and the filters applied
to anything taken from an ISO before it reaches the GRUB script."""
from __future__ import annotations

import re
from dataclasses import dataclass

from isolator.iso9660 import Iso

# Anything reaching a GRUB script is restricted to these characters: no
# space, quote, $, ; or backtick, so ISO content cannot inject commands.
# \Z, not $: "$" also matches before a trailing newline.
SAFE_PATH = re.compile(r"^[A-Za-z0-9._+/-]+\Z")
SAFE_ARG = re.compile(r"^[A-Za-z0-9._+/=:,-]+\Z")
SAFE_CLASS = re.compile(r"^[a-z0-9_-]+\Z")
ISO_SCAN = "iso-scan/filename=$iso"
# A kernel argument that is one whole GRUB variable, e.g. ${locale_opts}.
GRUB_VARIABLE = re.compile(r"^\$(\{[A-Za-z_][A-Za-z0-9_]*\}|[A-Za-z_][A-Za-z0-9_]*)\Z")


@dataclass
class Result:
    title: str = ""
    css_class: str = ""
    body: str = ""            # GRUB lines inside the menuentry, after loopback
    refusal: str = ""         # non-empty: recognised but not bootable
    addon: bytes | None = None  # extra initrd, referenced as $addon in body
    category: str = "live"    # "install" or "live": picks the automatic submenu


def readable_name(filename: str) -> str:
    """"Fedora-Workstation-Live-45-1.4.x86_64.iso" -> "Fedora Workstation Live 45 1.4"."""
    s = re.sub(r"\.iso$", "", filename, flags=re.I)
    s = re.sub(r"[._-]?(x86_64|amd64|64bit|x64)\b", "", s, flags=re.I)
    s = re.sub(r"[-_]+", " ", s).strip()
    return s[:1].upper() + s[1:]


def grub_path(iso: Iso, path: str) -> str:
    """Name of a file of the ISO as recorded in it, checked before it goes
    into a GRUB script: Rock Ridge names may contain newlines or quotes."""
    name = iso.real_name(path)
    if not SAFE_PATH.match(name):
        raise ValueError(f"unsafe file name in the ISO: {name!r}")
    return name


def menu_args(cfg: str, param: str = "iso-scan/filename") -> str:
    """Kernel arguments of the first `linux` line of the ISO's own menu,
    with `param` (the initrd's "find my ISO" option) set to our $iso."""
    m = re.search(r"^\s*linux\s+\S+(.*)$", cfg, re.M)
    if not m:
        raise ValueError("no linux line in the ISO's GRUB menu")
    ours = f"{param}=$iso"
    args = [ours if a == f"{param}=${{iso_path}}" else a for a in m.group(1).split()]
    # Variables the ISO's menu sets for itself are unset in ours: they would
    # expand to nothing, so they are dropped rather than refused.
    args = [a for a in args if not GRUB_VARIABLE.match(a)]
    for a in args:
        if a != ours and not SAFE_ARG.match(a):
            raise ValueError(f"unsafe kernel argument in the ISO's menu: {a!r}")
    if ours not in args:
        args.insert(0, ours)
    return " ".join(args)


def own_menu(iso: Iso) -> str:
    """The ISO's GRUB menu holding its kernel lines: loopback.cfg, or
    grub.cfg when loopback.cfg only sources it."""
    cfg = iso.read("boot/grub/loopback.cfg") if iso.has("boot/grub/loopback.cfg") else ""
    if not re.search(r"^\s*linux\s", cfg, re.M) and iso.has("boot/grub/grub.cfg"):
        cfg = iso.read("boot/grub/grub.cfg")
    return cfg
