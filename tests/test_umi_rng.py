"""Fail closed before compiling foreign input or continuing past a bad startup state."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from tools.probe_ram_mmu import probe
from tools.probe_umi_rng import exercise_provider, SYMBOLS, SELFTESTS
from tools.umi_rng_provider import build_provider


class RngProbeTests(unittest.TestCase):
    def test_changed_source_not_compiled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mc_aes.c").write_bytes(b"unexpected source revision")
            with self.assertRaisesRegex(ValueError, "unrecognized"):
                build_provider(root, root, root / "objects")
            self.assertFalse((root / "objects").exists())

    def test_reject_missing_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                build_provider(root, root, root / "objects")
            self.assertFalse((root / "objects").exists())

    def test_cpu_only_guest_cannot_claim_provider_test(self):
        with self.assertRaisesRegex(ValueError, "requires --virt-irq"):
            probe(None, None, None, 0, None, rng=True)

    def test_reject_preexisting_registration(self):
        symbols = {name: i for i, name in enumerate(sorted(SYMBOLS), 1)}
        cpu = Mock()
        cpu.read.return_value = bytes([1])
        with self.assertRaisesRegex(ValueError, "already present"):
            exercise_provider(cpu, symbols)
        cpu.run_to.assert_called_once_with(symbols["_minicrypto_init"])

    def test_stop_on_failed_selftest(self):
        symbols = {name: i for i, name in enumerate(sorted(SYMBOLS), 1)}
        cpu = Mock()
        cpu.read.side_effect = lambda address, length: bytes(length)
        cpu.reg.side_effect = lambda index: 0x1000 if index == 30 else 1
        with self.assertRaisesRegex(ValueError, "did not succeed"):
            exercise_provider(cpu, symbols)
        self.assertEqual([c.args[0] for c in cpu.run_to.call_args_list],
                         [symbols["_minicrypto_init"], symbols[SELFTESTS[0]], 0x1000])
