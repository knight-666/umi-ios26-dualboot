import struct
import unittest
from pathlib import Path

from tools.build_umi_platform import mib_source
from tools.link_umi_core import PLATFORM_CALLS, platform_baseline
from tools.ram_executable import BASE, core_flags, inspect


class PlatformTest(unittest.TestCase):
    def test_only_three_direct_gaps_can_change(self):
        before = {name: (False, True) for name in PLATFORM_CALLS}
        before["_export"] = (True, False)
        self.assertEqual(platform_baseline(before), {"_export": (True, False)})
        for name, value in (("_other", (False, True)), ("_sart_bootstrap", (True, True)),
                            ("_ml_enable_monitor", (True, False))):
            with self.assertRaises(ValueError):
                platform_baseline({**before, name: value})

    def test_mib_requires_pinned_source(self):
        with self.assertRaises(ValueError):
            mib_source(b"unrecognized revision")

    def test_standalone_keeps_layout_and_aliases(self):
        build = Path("/obj")
        flags = ["-static", "-alias_list", "/obj/all-alias.exp", "-exported_symbols_list",
                 "/obj//all-kpi.exp", "-sectcreate", "__LINKINFO", "__symbolsets",
                 "/obj//symbolsets.plist", "-segprot", "__LINKINFO", "r--", "r--"]
        self.assertEqual(core_flags(flags, build, "entry.exp"), flags[:4] + ["entry.exp"])
        self.assertEqual(flags[4], "/obj//all-kpi.exp")
        with self.assertRaises(ValueError):
            core_flags(flags[:-1], build, "entry.exp")

    def setUp(self):
        self.data = bytearray(0x4000)
        va = BASE + 0x3000000
        struct.pack_into("<8I", self.data, 0, 0xfeedfacf, 0x100000c, 0, 2, 2, 360, 1, 0)
        struct.pack_into("<II16s4Q4I", self.data, 32, 0x19, 72, b"__TEXT_EXEC", va,
                         0x4000, 0, 0x4000, 5, 5, 0, 0)
        struct.pack_into("<4I", self.data, 104, 5, 288, 6, 68)
        struct.pack_into("<Q", self.data, 376, va + 512)
        struct.pack_into("<I", self.data, 512, 0x14000002)
        self.symbols = {"__start": va + 512, "_start_first_cpu": va + 520}

    def test_loader_layout(self):
        self.assertEqual(inspect(self.data, self.symbols), tuple(self.symbols.values()))

    def test_bad_entry_permissions_commands_and_branch(self):
        for pos, value in [(12, 1), (24, 0), (36, 0), (88, 7), (92, 3),
                           (104, 0xc), (112, 0), (376, 1), (512, 0x14000001)]:
            data = self.data.copy()
            struct.pack_into("<I", data, pos, value)
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                inspect(data, self.symbols)
