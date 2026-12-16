"""Set the [theme] of multiboot/isolator.toml, keeping the rest of the file.

tomllib only reads TOML, and rewriting the file from parsed data would lose
the user's comments and layout, so the edit is made on the text. The
result is parsed back: a layout this edit does not understand is refused
rather than written half-changed.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from isolator.config import ConfigError, parse_config

THEME_HEADER = re.compile(r"^\s*\[\s*theme\s*\]\s*(#.*)?$")
ANY_HEADER = re.compile(r"^\s*\[")
ACCENT_LINE = re.compile(r"^(\s*accent\s*=\s*)\"[^\"\n]*\"(.*)$", re.DOTALL)


def _section(lines: list[str]) -> tuple[int, int] | None:
    """Line span of the [theme] table, header included."""
    start = next((i for i, l in enumerate(lines) if THEME_HEADER.match(l)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if ANY_HEADER.match(lines[i])),
               len(lines))
    # Comments and blank lines just above the next header belong to it.
    while end > start + 1 and lines[end - 1].strip()[:1] in ("", "#"):
        end -= 1
    return start, end


def _with_accent(lines: list[str], span: tuple[int, int], accent: str) -> list[str]:
    start, end = span
    for i in range(start + 1, end):
        m = ACCENT_LINE.match(lines[i])
        if m:
            return lines[:i] + [f'{m.group(1)}"{accent}"{m.group(2)}'] + lines[i + 1:]
    header = lines[start] if lines[start].endswith("\n") else lines[start] + "\n"
    return lines[:start] + [header, f'accent = "{accent}"\n'] + lines[start + 1:]


def _edit(text: str, accent: str | None) -> str:
    lines = text.splitlines(keepends=True)
    span = _section(lines)
    if accent is None:
        return "".join(lines[:span[0]] + lines[span[1]:]) if span else text
    if span:
        return "".join(_with_accent(lines, span, accent))
    if text and not text.endswith("\n"):
        text += "\n"
    return text + ("\n" if text else "") + f'[theme]\naccent = "{accent}"\n'


def set_theme(text: str, accent: str | None) -> str:
    """`text` with the theme accent set, or the [theme] table removed for None."""
    out = _edit(text, accent)
    try:
        theme = parse_config(out).theme
    except ConfigError as err:
        raise ConfigError(f"{err}; edit isolator.toml by hand") from None
    if (theme.accent if theme else None) != accent:
        raise ConfigError("could not set the theme in isolator.toml: edit it by hand")
    return out


def save_theme(path: Path, accent: str | None) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    out = set_theme(text, accent)
    # Atomic, like menu.cfg: a removed disk never leaves a half-written file.
    tmp = path.with_suffix(".toml.new")
    tmp.write_text(out, encoding="utf-8")
    os.replace(tmp, path)
