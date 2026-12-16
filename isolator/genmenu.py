"""Generate multiboot/menu.cfg: shared by gen-menu.py and the setup wizard."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from isolator.config import ConfigError, MenuConfig, load_config
from isolator.menu import analyse, arrange, check_syntax, render, resolve_default, write
from isolator.theme import missing_font


class MenuError(Exception):
    """Nothing was written: the menu on the disk is unchanged."""

    def __init__(self, message: str, menu: str | None = None):
        super().__init__(message)
        self.menu = menu                # the rejected menu, for gen-menu.py to print


@dataclass
class Outcome:
    kept: list
    hidden: list
    skipped: list
    menu: str
    warnings: list[str] = field(default_factory=list)
    target: Path | None = None      # None for a dry run


def _load(root: Path) -> MenuConfig:
    try:
        cfg = load_config(root / "multiboot" / "isolator.toml")
        problem = missing_font(cfg.theme)
    except ConfigError as err:
        problem = str(err)
    if problem:
        raise MenuError(f"{problem}\nNothing written: the current menu is unchanged.")
    return cfg


def _warnings(cfg: MenuConfig, kept) -> list[str]:
    if cfg.default and not resolve_default(cfg, {rel for rel, _ in kept}):
        return [f"default {cfg.default} is not in the menu (missing or hidden):"
                " GRUB will start on the first entry"]
    return []


def generate(root: Path, dry_run: bool = False) -> Outcome:
    """Analyse the ISOs under `root` and write the menu unless `dry_run`."""
    if not (root / "multiboot").is_dir():
        raise MenuError(f"{root}/multiboot not found: is the MULTIBOOT partition mounted?")
    cfg = _load(root)
    found, skipped = analyse(root)
    kept, hidden = arrange(found, cfg)
    menu = render(kept, cfg)
    errors = check_syntax(menu)
    if errors:
        raise MenuError(f"grub-script-check rejected the menu:\n{errors}", menu)
    out = Outcome(kept, hidden, skipped, menu, _warnings(cfg, kept))
    if not dry_run:
        out.target = write(root, kept, cfg)
    return out


def report_lines(out: Outcome) -> list[str]:
    lines = []
    for rel, r in out.kept:
        extra = " (+exFAT add-on)" if r.addon is not None else ""
        lines.append(f"  OK       {r.title:<45} {rel}{extra}")
    lines += [f"  hidden   {rel}" for rel in out.hidden]
    for rel, reason in out.skipped:
        lines.append(f"  skipped  {rel}\n           -> {reason}")
    return lines + [f"  WARNING  {w}" for w in out.warnings]
