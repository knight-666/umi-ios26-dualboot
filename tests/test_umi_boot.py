"""Test only the Android v2 container reader, without a firmware image."""
from io import BytesIO
import struct
import unittest

from tools.check_umi_boot import trees
from tools.check_umi_ram import interval, overlaps, ranges


def sample():
    header = bytearray(4096)
    header[:8] = b"ANDROID!"
    struct.pack_into("<II", header, 36, 4096, 2)
    for offset in (8, 16, 24, 1632):
        struct.pack_into("<I", header, offset, 37)
    region = (struct.pack(">II", 0xd00dfeed, 40) + bytes(32)) * 3
    struct.pack_into("<I", header, 1648, len(region))
    return header + bytearray(4096*4) + region


class TreeTests(unittest.TestCase):
    def test_ram_above_four_gib(self):
        cells = (0, 0xffffc000, 0, 0x8000, 1, 0x4000, 0, 0x8000)
        a, b = list(ranges(cells))
        self.assertEqual(a, (0xffffc000, 0x100004000))
        self.assertFalse(overlaps(a, b))
        self.assertTrue(overlaps(a, interval(0x100000000, 0x4000)))
        self.assertTrue(overlaps(b, interval(0x100004000, 1)))

    def test_invalid_reservations(self):
        for bad in ((), (1, 2, 3), (0, 0, 0, 0), (0, 0, 0, -1),
                    (0xffffffff, 0xffffffff, 0, 2), (0, 1 << 32, 0, 1)):
            with self.subTest(cells=bad), self.assertRaises(ValueError):
                list(ranges(bad))

    def test_three_distinct_headers(self):
        self.assertEqual([len(b) for b in trees(BytesIO(sample()))], [40, 40, 40])

    def test_bad_input(self):
        for offset in (0, 36, 40, 1648, -120, -80, -40, -36):
            bad = sample()
            bad[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                list(trees(BytesIO(bad)))

    def test_truncated_region(self):
        with self.assertRaises(ValueError):
            list(trees(BytesIO(sample()[:-1])))
