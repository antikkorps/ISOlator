"""Menu icons of the retro theme: a framed three-letter tag per --class.

Drawn from a built-in 3x5 pixel font rather than distribution logos, which
are trademarks and would be opaque binaries in the repository.
"""
from __future__ import annotations

from isolator.png import encode

WIDTH, HEIGHT, SCALE = 32, 16, 2
Rgb = tuple[int, int, int]

# Each glyph: five rows of three pixels, top to bottom, "1" lit.
GLYPHS = {
    "A": "010/101/111/101/101", "B": "110/101/110/101/110", "C": "011/100/100/100/011",
    "D": "110/101/101/101/110", "E": "111/100/110/100/111", "F": "111/100/110/100/100",
    "H": "101/101/111/101/101", "K": "101/101/110/101/101", "L": "100/100/100/100/111",
    "M": "111/111/101/101/101", "N": "101/111/111/111/101", "O": "010/101/101/101/010",
    "P": "110/101/110/100/100", "R": "110/101/110/101/101", "U": "101/101/101/101/111",
    "X": "101/101/010/101/101", "Y": "101/101/010/010/010", ">": "100/010/001/010/100",
}

# --class values set by the profiles (anaconda uses the .treeinfo family),
# plus "linux", which every entry carries as a fallback.
TAGS = {
    "debian": "DEB", "ubuntu": "UBU", "fedora": "FED", "arch": "ARC", "pop": "POP",
    "rocky": "RKY", "almalinux": "ALM", "rhel": "RHL", "redhat": "RHL", "centos": "CEN",
    "linux": "LNX", "submenu": ">>>",
}


def _lit(tag: str) -> set[tuple[int, int]]:
    """Badge coordinates covered by the scaled glyphs, centred."""
    x0 = (WIDTH - (len(tag) * 4 - 1) * SCALE) // 2
    y0 = (HEIGHT - 5 * SCALE) // 2
    lit = set()
    for n, char in enumerate(tag):
        for gy, row in enumerate(GLYPHS[char].split("/")):
            for gx, bit in enumerate(row):
                if bit == "1":
                    left, top = x0 + (n * 4 + gx) * SCALE, y0 + gy * SCALE
                    lit |= {(left + dx, top + dy) for dx in range(SCALE) for dy in range(SCALE)}
    return lit


def badge_pixels(tag: str, fg: Rgb, bg: Rgb) -> bytes:
    """Opaque background, so the badge stays readable on the selection bar."""
    lit = _lit(tag)
    out = bytearray()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            edge = x in (0, WIDTH - 1) or y in (0, HEIGHT - 1)
            out += bytes(fg if edge or (x, y) in lit else bg) + b"\xff"
    return bytes(out)


def icon_files(fg: Rgb, bg: Rgb) -> dict[str, bytes]:
    return {f"{css}.png": encode(WIDTH, HEIGHT, badge_pixels(tag, fg, bg))
            for css, tag in TAGS.items()}
