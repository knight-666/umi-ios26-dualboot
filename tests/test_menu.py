"""Small synthetic files for offline checks. No device or proprietary inputs."""
import gzip
import struct
import unittest

from tools.build_loader import verify_efi
from tools.pack_menu import extract_shim, menu_payload


def synthetic_efi():
    buf = bytearray(192)
    buf[:2] = b"MZ"
    struct.pack_into("<I4sH", buf, 60, 64, b"PE\0\0", 0xAA64)
    struct.pack_into("<H", buf, 88, 0x20B)
    struct.pack_into("<H", buf, 156, 10)
    return bytes(buf) + (b"darwin-board\0hakios-board\0umi26-abi\0UMI26: RAM menu\0"
                         b"UMI26 1024 RAM MENU ZH-04\0")


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.shim = b"S" * 16
        self.fd = b"F" * 32
        self.dtb = b"umi DTB"
        self.ramdisk = b"dummy"
        self.payload = menu_payload(synthetic_efi())
        self.page = 2048
        raw = self.shim + self.fd + self.payload
        kernel = gzip.compress(raw + bytes(-len(raw) % 16)) + self.dtb
        header = bytearray(self.page)
        struct.pack_into("<8s9I", header, 0, b"ANDROID!", len(kernel), 0, len(self.ramdisk),
                         0, 0, 0, 0, self.page, 1)
        struct.pack_into("<16s", header, 48, b"HACKiOS")
        struct.pack_into("<I", header, 1644, 1648)
        self.image = (bytes(header) + kernel.ljust(self.page, b"\0") +
                      self.ramdisk.ljust(self.page, b"\0"))

    def unpack(self, image):
        return extract_shim(image, self.fd, self.dtb, self.ramdisk, self.payload)

    def test_loader_architecture(self):
        good = synthetic_efi()
        verify_efi(good)
        for offset in (0, 60, 64, 68, 89, 156, 192):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                broken = bytearray(good)
                broken[offset] ^= 1
                verify_efi(broken)

    def test_core_probe_requires_its_own_loader_version(self):
        previous = synthetic_efi()
        probe = previous.replace(b"ZH-04", b"ZH-05")
        verify_efi(probe, core7=True)
        with self.assertRaises(ValueError):
            verify_efi(probe)
        with self.assertRaises(ValueError):
            verify_efi(previous, core7=True)
        self.assertEqual(menu_payload(probe).count(b"umi-ram-menu"), 1)

    def test_feature_probe_requires_its_own_loader_version(self):
        data = synthetic_efi()
        current = data.replace(b"ZH-04", b"ZH-06")
        verify_efi(current, features=True)
        for previous in (data, data.replace(b"ZH-04", b"ZH-05")):
            with self.assertRaises(ValueError):
                verify_efi(previous, features=True)
        with self.assertRaises(ValueError):
            verify_efi(current, core7=True)

    def test_preview_entries(self):
        magic, size = struct.unpack_from("<4sI", self.payload)
        self.assertEqual((magic, size), (b"XNUP", len(self.payload) - 8))
        pos = 8
        for name, data in ((b"loader.efi", synthetic_efi()), (b"umi-ram-menu", b"1\0")):
            label, length, reserved = struct.unpack_from("<16sII", self.payload, pos)
            self.assertEqual((label.rstrip(b"\0"), length, reserved), (name, len(data), 0))
            pos += 24
            self.assertEqual(self.payload[pos:pos+length], data)
            pos += (length + 15) & ~15
        self.assertEqual(self.payload[pos:], bytes(24))

    def test_package_round_trip(self):
        self.assertEqual(self.unpack(self.image), self.shim)

    def test_truncation_extra_data_or_wrong_header(self):
        for damaged in (b"", self.image[:-1], self.image + bytes(self.page)):
            with self.assertRaises(ValueError):
                self.unpack(damaged)
        for offset in (0, 8, 16, 24, 36, 40, 48, 1632, 1636, 1644, self.page * 2, -1):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                broken = bytearray(self.image)
                broken[offset] ^= 1
                self.unpack(broken)

    def test_mismatched_components(self):
        for attr in ("fd", "dtb", "ramdisk", "payload"):
            with self.subTest(part=attr):
                good = getattr(self, attr)
                setattr(self, attr, bytes(len(good)))
                with self.assertRaises(ValueError):
                    self.unpack(self.image)
                setattr(self, attr, good)


if __name__ == "__main__":
    unittest.main()
