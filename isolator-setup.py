#!/usr/bin/env python3
"""isolator-setup.py - set up an ISOlator USB disk step by step.

Picks the USB disk (the system disk and non-USB disks are never offered),
prepares it with install-multiboot.sh if needed (through sudo, which asks
for your password, and after you type YES), copies your ISOs, sets the
menu theme and generates the menu.

Usage:
    ./isolator-setup.py              # run it as your normal user, not with sudo
"""
from __future__ import annotations

import os
import shlex
import subprocess
import sys

from isolator.blockdev import list_candidates
from isolator.console import Cancelled, Console
from isolator.genmenu import generate
from isolator.mount import MountError, data_partition, ensure_mounted, unmount
from isolator.wizard import Deps, run


def system_deps() -> Deps:
    return Deps(list_candidates=list_candidates, data_partition=data_partition,
                # Inherits the terminal: sudo's password prompt and the typed YES.
                install=lambda argv: subprocess.run(argv).returncode,
                ensure_mounted=ensure_mounted, unmount=unmount, generate=generate)


def main() -> int:
    if len(sys.argv) > 1:
        print(__doc__.strip(), file=sys.stderr)
        return 0 if sys.argv[1] in ("-h", "--help") else 2
    # As root, the copied ISOs and the menu would belong to root on a disk
    # meant to be used by the user; sudo is asked for the install step only.
    if os.geteuid() == 0:
        sys.exit("Run it as your normal user, without sudo.")
    try:
        return run(Console(input, sys.stdout), system_deps())
    except (Cancelled, KeyboardInterrupt):
        print("\nCancelled.", file=sys.stderr)
        return 130
    except subprocess.CalledProcessError as err:
        sys.exit(f"ERROR: {shlex.join(err.cmd)} failed\n{err.stderr or ''}".rstrip())
    except MountError as err:
        sys.exit(f"ERROR: {err}")


if __name__ == "__main__":
    sys.exit(main())
