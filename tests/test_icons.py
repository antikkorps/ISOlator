import unittest

from isolator.icons import GLYPHS, HEIGHT, SCALE, TAGS, WIDTH, badge_pixels, icon_files

FG, BG = (0x33, 0xFF, 0x66), (0x0A, 0x0F, 0x0A)


def pixel(rgba: bytes, x: int, y: int) -> tuple[int, ...]:
    i = (y * WIDTH + x) * 4
    return tuple(rgba[i:i + 4])


class BadgeTest(unittest.TestCase):
    def test_every_tag_can_be_drawn(self):
        for css, tag in TAGS.items():
            self.assertEqual(len(tag), 3, css)
            self.assertTrue(set(tag) <= set(GLYPHS), css)

    def test_every_glyph_is_3_by_5(self):
        for char, rows in GLYPHS.items():
            self.assertEqual([len(r) for r in rows.split("/")], [3] * 5, char)

    def test_size_and_opaque_frame(self):
        rgba = badge_pixels("LNX", FG, BG)
        self.assertEqual(len(rgba), WIDTH * HEIGHT * 4)
        for x, y in [(0, 0), (WIDTH - 1, 0), (0, HEIGHT - 1), (WIDTH - 1, HEIGHT - 1)]:
            self.assertEqual(pixel(rgba, x, y), FG + (255,))

    def test_glyph_pixels_are_scaled_inside(self):
        # "L" is lit on its whole left column and off at its top right.
        rgba = badge_pixels("LLL", FG, BG)
        x0 = (WIDTH - (3 * 3 * SCALE + 2 * SCALE)) // 2
        y0 = (HEIGHT - 5 * SCALE) // 2
        for y in range(y0, y0 + 5 * SCALE):
            self.assertEqual(pixel(rgba, x0, y), FG + (255,))
        self.assertEqual(pixel(rgba, x0 + 2 * SCALE, y0), BG + (255,))

    def test_one_png_per_class(self):
        files = icon_files(FG, BG)
        self.assertEqual(set(files), {f"{css}.png" for css in TAGS})
        self.assertTrue(all(data.startswith(b"\x89PNG") for data in files.values()))


if __name__ == "__main__":
    unittest.main()
