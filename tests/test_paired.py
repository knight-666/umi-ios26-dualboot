import struct
import unittest
from unittest.mock import patch

from tools import probe_paired as pair
from tools.build_umi_platform import build
from tools.ram_guest_tree import guest_tree


class PairedTest(unittest.TestCase):
    def test_paired_tree(self):
        tree = guest_tree(pair.mmu.PHYS, 6335 << 20, paired=True)
        self.assertIn(struct.pack("<32sII", b"reg", 4, 7), tree)
        self.assertIn(struct.pack("<32sI4s", b"psci-method", 4, b"hvc\0"), tree)
        self.assertIn(struct.pack("<QQ", 0x7f00000, 0x10000), tree)
        self.assertNotIn(struct.pack("<32sII", b"reg", 4, 0x700), tree)
        with self.assertRaises(ValueError):
            guest_tree(pair.mmu.PHYS, 6335 << 20, virt=True, paired=True)
        with self.assertRaises(ValueError):
            build(None, None, None, virt=True, paired=True)

    def test_wrong_build(self):
        valid = [f"1000 s {name}" for name in sorted(pair.NEEDED)]
        self.assertEqual(set(pair.parse_symbols(valid)), pair.NEEDED)
        for lines in (valid[1:], valid + valid[:1], valid + ["1234 s _umi26_irq_selftest"]):
            with self.assertRaises(ValueError):
                pair.parse_symbols(lines)
        with patch("tools.probe_ram_mmu.subprocess.check_output", return_value="\n".join(valid)):
            with self.assertRaisesRegex(ValueError, "probe_paired"):
                pair.mmu.probe(None, None, None, 0, None)

    def test_outcomes_cannot_substitute_for_each_other(self):
        cases = {None: (0, 4, 1, 1), "silent": (6, 0, 0, 1), "stalled": (6, 0, 1, 1),
                 "held": (6, 4, 1, 1)}
        for fault, result in cases.items():
            pair.check_result(*result, fault)
            for other, wrong in cases.items():
                if other != fault:
                    with self.assertRaises(ValueError):
                        pair.check_result(*wrong, fault)
            for code in range(1, 6):
                with self.assertRaises(ValueError):
                    pair.check_result(code, *result[1:], fault)
        with self.assertRaises(ValueError):
            pair.check_result(6, 0, 0, 0, "silent")
        with self.assertRaises(ValueError):
            pair.check_result(0, 3, 1, 1, None)

    def test_bad_addresses(self):
        first = pair.mmu.BASE + pair.mmu.LOAD - pair.mmu.PHYS
        self.assertEqual(pair.physical({"a": first}, "a"), pair.mmu.LOAD)
        for bad in (first - 4, first + 1, pair.mmu.BASE + pair.mmu.TREE - pair.mmu.PHYS):
            with self.assertRaises(ValueError):
                pair.physical({"a": bad}, "a")
