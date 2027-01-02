"""Evidence checks for the VM-only signature and v4 query probe."""
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

from tools import probe_umi_signed as signed


class SignedTests(unittest.TestCase):
    def test_expected_execution(self):
        path = signed.Monitor.sequence
        self.assertEqual(tuple(event for event in path if event in signed.boot.POINTS), signed.boot.EXPECTED)
        for name, count in ((signed.SIGNATURE, 9), (signed.VERIFY, 10), (signed.QUERY, 5),
                            (signed.TOKEN, 3), (signed.LOOKUP, 2), (signed.UUID, 1)):
            self.assertEqual(path.count(name), count)
        for name in signed.ATTRS:
            self.assertEqual(path.count(name), 1)
        self.assertLess(path.index(signed.SIGNATURE), path.index(signed.TOKEN))
        self.assertLess(path.index(signed.UUID), path.index("_trust_cache_runtime_init"))

    def test_extraction_cannot_replace_signature_evidence(self):
        path = signed.Monitor.sequence
        for name, count in ((signed.EXTRACT, 20), (signed.CONSTRUCT, 11), (signed.MODULE, 5),
                            (signed.CAPS, 2), (signed.MATCH, 3), (signed.TYPE, 2)):
            self.assertEqual(path.count(name), count)
        initial = path.index(signed.START) + 1
        self.assertEqual(path[initial:initial+len(signed.PRECHECK)], signed.PRECHECK)
        after = len(path) - path[::-1].index(signed.VERIFY)
        self.assertEqual(path[after:after+len(signed.BIND)], signed.BIND)
        self.assertLess(path.index(signed.MATCH), path.index(signed.SIGNATURE))
        self.assertLess(path.index(signed.SIGNATURE), path.index(signed.TYPE))
        self.assertNotIn("_amfi_interface_register", path)
        self.assertNotIn("_img4_interface_register", path)

    def test_private_handoff(self):
        mm = signed.mm
        data = bytes(range(48))
        for size in (2047 << 20, 6335 << 20):
            tree = mm.guest_tree(mm.PHYS, size, virt=True, tree_pa=mm.TREE, lab_module=data)
            pos = tree.index(b"UMI-Lab-Range")
            self.assertEqual(struct.unpack_from("<I", tree, pos + 32), (16,))
            phys, length = struct.unpack_from("<QQ", tree, pos + 36)
            self.assertEqual(phys - mm.TREE, tree.index(b"UMI-Lab-Bytes") + 36)
            self.assertEqual(length, 56)
            self.assertEqual(tree[phys-mm.TREE:phys-mm.TREE+length], struct.pack("<II", 1, 8) + data)
            self.assertNotIn(b"TrustCache", tree)
            self.assertNotIn(b"UMI-Lab-", mm.guest_tree(mm.PHYS, size, virt=True))
        for virt, pa, mod in ((False, mm.TREE, data), (True, None, data), (True, mm.TREE+1, data),
                              (True, mm.TREE, data[:-1]), (True, mm.TREE, data+b"x")):
            with self.assertRaises(ValueError):
                mm.guest_tree(mm.PHYS, size, virt=virt, tree_pa=pa, lab_module=mod)

    def test_lab_call_frames(self):
        path = signed.Monitor.sequence
        self.assertEqual(path.count("return lab"), 12)
        self.assertEqual(path.count(signed.HANDOFF), 1)
        self.assertNotIn("return lab", signed.Monitor.points)
        self.assertNotIn("_load_static_trust_cache", path)
        for name, cases in signed.EXPECT.items():
            self.assertEqual(path.count(name), 6)
            self.assertEqual(sum(rc == 0 for _, _, rc in cases), 1)
            for i, (kind, length, error) in enumerate(cases):
                for fault in ("none", "type", "size", "result", "component"):
                    with self.subTest(name=name, i=i, fault=fault):
                        monitor = signed.Monitor()
                        monitor.loads[name] = i
                        cpu = Mock()
                        cpu.packet.return_value = "OK"
                        pc = signed.mm.BASE + signed.mm.LOAD - signed.mm.PHYS + 4096
                        regs = {0: 1, 1: kind ^ (fault == "type"), 2: 1, 3: 1, 4: 75,
                                5: 1, 30: pc, 32: pc}
                        regs[6 if name == signed.PACKET else 4] = length - (fault == "size")
                        cpu.reg.side_effect = regs.__getitem__

                        def run():
                            monitor.check(cpu, {}, name, {})
                            regs[0] = ((error ^ (fault == "result")) << 8 |
                                       ((name == signed.PACKET) ^ (fault == "component")))
                            monitor.returned(cpu, "return lab")
                            self.assertEqual(monitor.loads[name], i + 1)
                            self.assertIsNone(monitor.pending)

                        if fault == "none":
                            run()
                        else:
                            with self.assertRaises(ValueError):
                                run()

    def test_handoff_mismatch_stays_unpublished(self):
        blocked = signed.Mismatch()
        self.assertEqual(tuple(n for n in blocked.sequence if n in signed.boot.POINTS), signed.boot.EXPECTED)
        self.assertEqual(blocked.events[-4:], (signed.RAW, "return lab", signed.QUERY, signed.LOOKUP))
        self.assertEqual(blocked.events.count(signed.RAW), 5)
        self.assertEqual(blocked.events.count(signed.PACKET), 6)
        self.assertTrue(all(case[2] != 0 for case in blocked.expected[signed.RAW]))
        self.assertNotIn(signed.GATE, blocked.sequence)
        self.assertNotIn(signed.TOKEN, blocked.sequence)
        self.assertEqual(blocked.points, signed.Monitor.points)
        syms = {signed.RESULT: 64, "_img4if": 128, "_amfi": 136, "_libCoreEntitlements": 144}
        syms.update(dict(zip(signed.COUNTS, (152, 156, 160))))
        blocked.loads = {k: len(v) for k, v in blocked.expected.items()}
        cpu = Mock()
        for state in (blocked.final_status, signed.Monitor.final_status, (2, 9, 1, 1, 0, 1, 1, 0)):
            cpu.read.side_effect = lambda addr, n: struct.pack("<8I", *state) if addr == 64 else bytes(n)
            if state == blocked.final_status:
                blocked.check(cpu, syms, "_panic", {})
            else:
                with self.assertRaises(ValueError):
                    blocked.check(cpu, syms, "_panic", {})

    def test_type_checks_cannot_reach_system_loader(self):
        self.assertIn("_xnu_load_trust_cache", signed.Monitor.points)
        self.assertNotIn("_xnu_load_trust_cache", signed.Monitor.sequence)
        self.assertNotIn("return gate", signed.Monitor.points)
        self.assertEqual(signed.Monitor.sequence.count(signed.GATE), 4)
        for fault in ("none", "type", "caller", "pc", "result"):
            with self.subTest(fault=fault):
                monitor = signed.Monitor()
                cpu = Mock()
                cpu.packet.return_value = "OK"
                pc = signed.mm.BASE + signed.mm.LOAD - signed.mm.PHYS + 4096

                def run():
                    for kind in (0, 1, 2, 255):
                        cpu.reg.side_effect = {0: kind + (fault == "type"), 2: 75, 4: 13, 5: 0,
                                               6: 0, 30: pc + (fault == "caller")}.__getitem__
                        monitor.check(cpu, {}, signed.GATE, {})
                        cpu.reg.side_effect = {0: 0 if fault == "result" else 4,
                                               32: pc + (fault == "pc")}.__getitem__
                        monitor.returned(cpu, "return gate")
                    self.assertEqual(monitor.calls, 4)
                    self.assertIsNone(monitor.pending)

                if fault == "none":
                    run()
                else:
                    with self.assertRaises(ValueError):
                        run()

    def test_counters_and_registration_slots(self):
        syms = {signed.RESULT: 64, "_img4if": 128, "_amfi": 136, "_libCoreEntitlements": 144}
        syms.update(dict(zip(signed.COUNTS, (152, 156, 160))))
        monitor = signed.Monitor()
        for name in (signed.START, "_umi26_trust_sample", "_trust_cache_runtime_init", "_panic"):
            monitor.calls = 0 if name == signed.START else 4
            monitor.loads = {k: 0 if name == signed.START else 6 for k in signed.EXPECT}
            counts = (0,) * 8 if name == signed.START else (1, 9, 1, 1, 1, 1, 1, 1)
            for bad in (None, *range(8), 128, 136, 144, 152, 156, 160):
                cpu = Mock()
                values = [v + (i == bad) for i, v in enumerate(counts)]
                cpu.read.side_effect = lambda addr, n: (struct.pack("<8I", *values) if addr == 64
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
        payload = signed.lab_payload(data)
        self.assertEqual(payload[:27], b"0I\x16\x04IM4P\x16\x04umil\x16\x09UMI26 LAB\x040")
        self.assertEqual(payload[27:], data["sample_message"][80:])
        # Check DER tag boundaries with an independent reader. Its output
        # contains sample bytes and should never go to the terminal.
        parsed = subprocess.check_output(["openssl", "asn1parse", "-inform", "DER"], input=payload)
        self.assertEqual(len(parsed.splitlines()), 5)
        self.assertEqual(parsed.count(b"IA5STRING"), 3)
        self.assertIn(b"OCTET STRING", parsed)
        for wrong in (b"", bytes(128), data["sample_message"] + b"x"):
            with self.assertRaises(ValueError):
                signed.lab_payload({"sample_message": wrong})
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
