"""Terminal wizard: prepare a USB disk, copy ISOs, pick a theme, make the menu.

Every system action goes through Deps, so the whole journey is tested
without a disk; the destructive step stays install-multiboot.sh, with its
own serial, USB and system-disk guard rails and its typed YES.
"""
from __future__ import annotations

import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from isolator.blockdev import Candidate
from isolator.config import ConfigError
from isolator.console import Console, human_size
from isolator.copyiso import CopyError, copy_iso, plan_copy, safe_dir
from isolator.genmenu import MenuError, Outcome, report_lines
from isolator.tomledit import save_theme

INSTALLER = Path(__file__).resolve().parent.parent / "install-multiboot.sh"
DEFAULT_DIR = "x86_64"
KEEP = object()
THEMES = [("Keep the current setting", KEEP), ("Retro theme, green", "green"),
          ("Retro theme, amber", "amber"), ("GRUB's plain text menu", None)]


@dataclass
class Deps:
    list_candidates: Callable[[], list[Candidate]]
    data_partition: Callable[[str], tuple[str, str | None] | None]
    install: Callable[[list[str]], int]
    ensure_mounted: Callable[[str], str]
    unmount: Callable[[str], None]
    generate: Callable[[Path], Outcome]
    free_space: Callable[[Path], int] = lambda root: shutil.disk_usage(root).free


def describe(c: Candidate) -> str:
    text = f"{c.path}  {human_size(c.size)}  {c.model or 'unknown model'}  (serial {c.serial})"
    # Offered anyway: the user may mean it, but must see what erasing would break.
    return text + (f"  IN USE: {', '.join(c.in_use)}" if c.in_use else "")


def choose_disk(con: Console, candidates: list[Candidate]) -> Candidate | None:
    for c in candidates:
        if c.refusal:
            con.say(f"  -  {c.path}  {human_size(c.size)}  {c.model or 'unknown model'}:"
                    f" not offered, {c.refusal}")
    usable = [c for c in candidates if c.refusal is None]
    if not usable:
        con.say("No usable USB disk found: plug the USB disk in, then run this again.")
        return None
    # No default: the user must name the disk they are about to erase.
    return usable[con.choose("Disk to use", [describe(c) for c in usable])]


def _install(con: Console, disk: Candidate, deps: Deps) -> bool:
    con.say(f"\nEVERYTHING on {describe(disk)} will be erased.")
    if not con.confirm("Prepare this disk?"):
        return False
    argv = ["sudo", str(INSTALLER), disk.path, disk.serial]
    con.say(f"Running: {shlex.join(argv)}")
    con.say("sudo asks for your password, then the installer asks you to type YES.")
    if deps.install(argv) != 0:
        con.say("The installer failed: nothing more is done.")
        return False
    return True


def ready_disk(con: Console, disk: Candidate, deps: Deps) -> bool:
    """True once the disk holds an ISOlator layout, prepared now or before."""
    if deps.data_partition(disk.path) is not None:
        keep = con.choose("This disk is already an ISOlator disk",
                          ["Keep its ISOs, add more and update the menu",
                           "Erase it and start again"], default=0)
        if keep == 0:
            return True
    return _install(con, disk, deps)


def _ask_dir(con: Console) -> str:
    while True:
        try:
            return safe_dir(con.ask(f"Folder on the disk for the ISOs [{DEFAULT_DIR}]: ")
                            or DEFAULT_DIR)
        except CopyError as err:
            con.say(f"  {err}")


def _copy_one(con: Console, src: Path, root: Path, subdir: str, free: int) -> None:
    if not src.is_file():
        con.say(f"  {src}: file not found")
        return
    try:
        dest = plan_copy(src, root, subdir, free)
    except CopyError as err:
        con.say(f"  {err}")
        return
    con.say(f"  {src.name} -> /{dest.relative_to(root).as_posix()}")
    try:
        copy_iso(src, dest, lambda done: con.progress(done, src.stat().st_size))
    except OSError as err:
        con.say(f"\n  copy failed: {err}")   # ends the progress line


def _paths(answer: str) -> list[Path]:
    """One typed path, or several dropped ones: terminals quote dropped files."""
    if Path(answer).expanduser().is_file():
        return [Path(answer).expanduser()]
    try:
        return [Path(name).expanduser() for name in shlex.split(answer)]
    except ValueError:              # unbalanced quote
        return [Path(answer).expanduser()]


def copy_isos(con: Console, root: Path, free_space: Callable[[Path], int]) -> None:
    subdir = _ask_dir(con)
    con.say("Type or drag ISO files here (several at once is fine); empty line to finish.")
    while answer := con.ask("ISO file(s): "):
        for src in _paths(answer):
            _copy_one(con, src, root, subdir, free_space(root))


def choose_theme(con: Console, root: Path) -> None:
    choice = THEMES[con.choose("Menu look", [label for label, _ in THEMES], default=0)][1]
    if choice is KEEP:
        return
    try:
        save_theme(root / "multiboot" / "isolator.toml", choice)
    except (ConfigError, OSError) as err:
        con.say(f"  theme not changed: {err}")


def make_menu(con: Console, root: Path, generate: Callable[[Path], Outcome]) -> bool:
    con.say("Reading the ISOs and writing the menu...")
    try:
        out = generate(root)
    except (MenuError, OSError) as err:
        con.say(f"ERROR: {err}")
        return False
    for line in report_lines(out):
        con.say(line)
    con.say(f"Menu written: {len(out.kept)} entries.")
    return True


def run(con: Console, deps: Deps) -> int:
    disk = choose_disk(con, deps.list_candidates())
    if disk is None or not ready_disk(con, disk, deps):
        return 1
    root = Path(deps.ensure_mounted(disk.path))
    con.say(f"The disk is mounted on {root}.")
    copy_isos(con, root, deps.free_space)
    choose_theme(con, root)
    ok = make_menu(con, root, deps.generate)
    if con.confirm("Unmount the disk so it can be unplugged?", default=True):
        deps.unmount(disk.path)
        con.say("You can unplug the disk.")
    return 0 if ok else 1
