"""Trust observation tests. No guest registration or verifier is supplied."""
import struct
import unittest
from unittest.mock import Mock, call

from tools.probe_ram_mmu import (Guest, LEGACY_BYTES, TRUST_BYTES, channel_bytes,
                                 check_channel, check_trust, probe)
from tools.probe_umi_rng import registrations


def channel():
    raw = bytearray(TRUST_BYTES)
    live = 0x10000
    struct.pack_into("<8s9Q8sQ", raw, 0, b"XNULIVE!", 6, live + 137, live + 128,
                     live + 132, live + 136, 128, 0, 0, 0, b"XNULIVE2", 0)
    raw[128] = 128
    raw[137:233] = (b" " * 15 + b"\n") * 6
    raw[233:265] = b"IMG4  missing  \nAMFI  missing  \n"
    return live, raw


class TrustTests(unittest.TestCase):
    def test_requires_rng_guest(self):
        for virt, rng in ((False, False), (True, False), (False, True)):
            with self.assertRaisesRegex(ValueError, "trust diagnostics require"):
                probe(None, None, None, 0, None, virt, rng, trust=True)

    def test_watch_both_registration_entries(self):
        guest = Mock()
        guest.packet.return_value = "OK"
        Guest.watch_registrations(guest, {"_img4_interface_register": 32,
                                          "_amfi_interface_register": 64})
        self.assertEqual(guest.packet.call_args_list, [call("Z1,20,4"), call("Z1,40,4")])
        guest.packet.return_value = "E01"
        with self.assertRaisesRegex(ValueError, "cannot monitor"):
            Guest.watch_registrations(guest, {"_img4_interface_register": 32})

    def test_slot_reads_do_not_short_circuit(self):
        for image, amfi in ((0, 0), (0, 4), (8, 0), (8, 4)):
            cpu = Mock()
            cpu.read.side_effect = [struct.pack("<Q", x) for x in (image, amfi)]
            result = registrations(cpu, {"_img4if": 16, "_amfi": 24})
            self.assertEqual(cpu.read.call_args_list, [call(16, 8), call(24, 8)])
            self.assertEqual(result, (bool(image), bool(amfi)))

    def test_size_and_publication(self):
        self.assertEqual(channel_bytes({}), LEGACY_BYTES)
        self.assertEqual(channel_bytes({"_umi26_trust_sample": 1}), TRUST_BYTES)
        live, raw = channel()
        check_channel(raw, live, 6)
        for byte in (48, 128, 248, 264, 265):
            broken = raw.copy()
            broken[byte] ^= 1
            with self.subTest(byte=byte), self.assertRaises(ValueError):
                check_channel(broken, live, 6)
        raw[8], raw[128] = 5, 80
        with self.assertRaisesRegex(ValueError, "invalid progress"):
            check_channel(raw, live, 5)
        raw[233:] = bytes(33)
        check_channel(raw, live, 5)

    def test_slot_and_log_must_agree(self):
        _, raw = channel()
        check_trust(raw, (False, False))
        for byte in range(233, 265):
            broken = raw.copy()
            broken[byte] ^= 1
            with self.subTest(byte=byte), self.assertRaisesRegex(ValueError, "disagrees"):
                check_trust(broken, (False, False))
        for slots in ((True, False), (False, True), (True, True)):
            with self.assertRaisesRegex(ValueError, "disagrees"):
                check_trust(raw, slots)
            report = raw.copy()
            for start, exists in zip((239, 255), slots):
                if exists:
                    report[start:start + 10] = b"present  \n"
            with self.assertRaisesRegex(ValueError, "review provider"):
                check_trust(report, slots)
