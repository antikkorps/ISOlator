"""Questions and progress for the terminal wizard.

Input and output are passed in, so the wizard can be tested with scripted
answers and a GUI front-end can later provide its own.
"""
from __future__ import annotations

from typing import Callable, TextIO


class Cancelled(Exception):
    """The user closed the input (Ctrl-D): stop without doing anything more."""


def human_size(size: int) -> str:
    # Decimal units: what is printed on the USB stick's box.
    if size >= 10**9:
        return f"{size / 10**9:.1f} GB"
    return f"{size // 10**6} MB"


class Console:
    def __init__(self, read: Callable[[str], str], out: TextIO):
        self._read, self._out = read, out
        self._last_pct: int | None = None

    def say(self, text: str = "") -> None:
        print(text, file=self._out)

    def ask(self, prompt: str) -> str:
        try:
            return self._read(prompt).strip()
        except EOFError:
            raise Cancelled from None

    def choose(self, prompt: str, options: list[str], default: int | None = None) -> int:
        """0-based index of the option picked; options are shown from 1."""
        for i, label in enumerate(options, 1):
            self.say(f"  {i}) {label}")
        hint = f" [{default + 1}]" if default is not None else ""
        while True:
            answer = self.ask(f"{prompt}{hint}: ")
            if not answer and default is not None:
                return default
            if answer.isdigit() and 1 <= int(answer) <= len(options):
                return int(answer) - 1
            self.say(f"  Please type a number from 1 to {len(options)}.")

    def confirm(self, prompt: str, default: bool = False) -> bool:
        answer = self.ask(f"{prompt} [{'Y/n' if default else 'y/N'}] ").lower()
        return default if not answer else answer in ("y", "yes")

    def progress(self, done: int, total: int) -> None:
        pct = 100 * done // total if total else 100
        if pct != self._last_pct:
            self._out.write(f"\r  {pct:3d}%")
            self._out.flush()
            self._last_pct = pct
        if done >= total:
            self._out.write("\n")
            self._last_pct = None
