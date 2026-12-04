import struct
import unittest
import zlib

from isolator.png import encode


def chunks(data: bytes):
    """(type, payload) of each chunk, checking every CRC on the way."""
    pos, out = 8, []
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind, payload = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        assert crc == zlib.crc32(kind + payload), kind
        out.append((kind, payload))
        pos += 12 + length
    return out


class EncodeTest(unittest.TestCase):
    def test_signature_and_chunk_order(self):
        data = encode(2, 1, bytes(8))
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual([k for k, _ in chunks(data)], [b"IHDR", b"IDAT", b"IEND"])

    def test_header_is_8_bit_rgba(self):
        _, ihdr = chunks(encode(3, 2, bytes(24)))[0]
        self.assertEqual(struct.unpack(">IIBBBBB", ihdr), (3, 2, 8, 6, 0, 0, 0))

    def test_pixels_round_trip_with_filter_none(self):
        pixels = bytes(range(16))
        _, idat = chunks(encode(2, 2, pixels))[1]
        self.assertEqual(zlib.decompress(idat), b"\0" + pixels[:8] + b"\0" + pixels[8:])

    def test_wrong_pixel_count_is_refused(self):
        with self.assertRaises(ValueError):
            encode(2, 2, bytes(15))


if __name__ == "__main__":
    unittest.main()
