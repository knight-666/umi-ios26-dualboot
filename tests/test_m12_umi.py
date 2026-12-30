"""Offline M12 build and exit selection checks."""
import struct
import unittest
from pathlib import Path

from tools import probe_m12_umi as probe
from tools.build_umi_platform import build
from tools.build_xnu_probe import compile_component


class M12UmiTest(unittest.TestCase):
    def test_build_isolation(self):
        for mode in ("virt", "paired"):
            with self.assertRaises(ValueError):
                build(None, None, None, m12=True, **{mode: True})
            with self.assertRaises(ValueError):
                compile_component(None, Path("umi26_irq.c"), None, None, "machine_routines",
                                  m12=True, **{mode: True})
        with self.assertRaises(ValueError):
            compile_component(None, Path("umi26_early.c"), None, None, "umi26_board", m12=True)

    def test_requires_umi_exit_and_no_irq_handler(self):
        valid = [f"1000 s {name}" for name in sorted(probe.NEEDED)]
        self.assertEqual(probe.parse_symbols(valid).keys(), probe.NEEDED)
        for bad in (valid[1:], valid + valid[:1], valid + ["1234 s _umi26_irq_selftest"],
                    valid + ["1000 s _umi26_paired_off"], valid + ["2000 s _umi26_handle_irq"]):
            with self.assertRaises(ValueError):
                probe.parse_symbols(bad)

    def test_single_aligned_smc(self):
        smc, hvc = struct.pack("<I", 0xd4000003), struct.pack("<I", 0xd4000002)
        self.assertEqual(probe.find_smc(bytes(12) + smc), 12)
        for bad in (bytes(16), hvc, b"\x00" + smc, smc * 2):
            with self.assertRaises(ValueError):
                probe.find_smc(bad)
