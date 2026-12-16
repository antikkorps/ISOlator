#!/usr/bin/env python3
"""gen-menu.py - generate the GRUB menu of the multiboot disk from its ISOs.

Each ISO is read in place (built-in ISO9660 reader: no mount, no sudo) and
recognised by its content. Casper ISOs (Ubuntu, Mint) and Debian installer
ISOs also get an extra initrd in multiboot/addons/ that adds exFAT support.

Usage:
    ./gen-menu.py                    # writes /media/$USER/MULTIBOOT/multiboot/menu.cfg
    ./gen-menu.py --root /path/to/MULTIBOOT
    ./gen-menu.py --dry-run          # print the menu, write nothing

Hand-written entries go in multiboot/local.cfg on the disk; timeout, default
entry, order, hidden entries, submenus and the theme in
multiboot/isolator.toml (see examples/).
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from isolator.genmenu import MenuError, generate, report_lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=Path(f"/media/{getpass.getuser()}/MULTIBOOT"),
                    help="mount point of the MULTIBOOT partition")
    ap.add_argument("--dry-run", action="store_true", help="print the menu without writing it")
    args = ap.parse_args()
    try:
        out = generate(args.root, dry_run=args.dry_run)
    except MenuError as err:
        if err.menu:
            print(err.menu)
        sys.exit(f"ERROR: {err}")
    for line in report_lines(out):
        print(line, file=sys.stderr)
    if out.target is None:
        print(out.menu)
    else:
        print(f"\n{out.target} written ({len(out.kept)} entries, previous menu in menu.cfg.bak)",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
