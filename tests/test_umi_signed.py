"""Evidence checks for the VM-only signature and v4 query probe."""
import hashlib
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock

from tools import probe_umi_signed as signed


class SignedTests(unittest.TestCase):
    def test_expected_execution(self):
        path = signed.Monitor.sequence
        self.assertEqual(tuple(event for event in path if event in signed.boot.POINTS), signed.boot.EXPECTED)
        for name, count in ((signed.SIGNATURE, 8), (signed.VERIFY, 9), (signed.QUERY, 4),
                            (signed.TOKEN, 3), (signed.LOOKUP, 2), (signed.UUID, 1)):
            self.assertEqual(path.count(name), count)
        for name in signed.ATTRS:
            self.assertEqual(path.count(name), 1)
        self.assertLess(path.index(signed.SIGNATURE), path.index(signed.TOKEN))
        self.assertLess(path.index(signed.UUID), path.index("_trust_cache_runtime_init"))

    def test_counters_and_registration_slots(self):
        syms = {signed.RESULT: 64, "_img4if": 128, "_amfi": 136, "_libCoreEntitlements": 144}
        monitor = signed.Monitor()
        for name in (signed.START, "_umi26_trust_sample", "_trust_cache_runtime_init", "_panic"):
            counts = (0,) * 5 if name == signed.START else (1, 8, 1, 1, 1)
            for bad in (None, *range(5), 128, 136, 144):
                cpu = Mock()
                values = [v + (i == bad) for i, v in enumerate(counts)]
                cpu.read.side_effect = lambda addr, n: (struct.pack("<5I", *values) if addr == 64
                                                         else int(addr == bad).to_bytes(n, "little"))
                if bad is None:
                    monitor.check(cpu, syms, name, {})
                else:
                    with self.assertRaises(ValueError):
                        monitor.check(cpu, syms, name, {})

    def test_reject_other_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "different"
            path.write_bytes(b"unreviewed archive")
            with self.assertRaisesRegex(ValueError, "Monocypher"):
                signed.library(path, directory)
            self.assertEqual(list(directory.iterdir()), [path])

    @unittest.skipUnless(os.getenv("UMI26_SIGNED_DISK"), "requires local fixture and cryptography")
    def test_independent_verification(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        program = signed.read_program(Path(os.environ["UMI26_SIGNED_DISK"]))
        data = signed.sample_data(program)
        key = Ed25519PublicKey.from_public_bytes(data["sample_public_key"])
        signature = data["sample_signature"]
        message = data["sample_message"]
        self.assertEqual(set(data), {"sample_program", "sample_message", "sample_signature",
                                     "malformed_signature", "other_signature", "sample_public_key",
                                     "sample_uuid"})
        self.assertEqual(len(message), 128)
        self.assertEqual(message[:16], signed.DOMAIN)
        self.assertEqual(message[16:48], hashlib.sha256(program).digest())
        self.assertEqual(message[48:80], hashlib.sha256(program[49576:]).digest())
        self.assertEqual(struct.unpack_from("<I16sI20s4B", message, 80),
                         (2, data["sample_uuid"], 1, message[48:68], 2, 0, 0, 0))
        key.verify(signature, message)
        key.verify(data["malformed_signature"], message[:-1] + b"\x01")
        with self.assertRaises(InvalidSignature):
            key.verify(data["other_signature"], message)
        for pos in (0, 16, 48, 80, 84, 100, 104, 124, 125, 126, 127):
            changed = bytearray(message)
            changed[pos] ^= 1
            with self.assertRaises(InvalidSignature):
                key.verify(signature, bytes(changed))
        second = signed.sample_data(program)
        self.assertNotEqual(second["sample_public_key"], data["sample_public_key"])
        self.assertNotEqual(second["sample_uuid"], data["sample_uuid"])
        with self.assertRaises(InvalidSignature):
            key.verify(second["sample_signature"], second["sample_message"])
        for offset in (16384, 49552, 49576):
            changed = bytearray(program)
            changed[offset] ^= 1
            with self.assertRaises(ValueError):
                signed.sample_data(bytes(changed))
