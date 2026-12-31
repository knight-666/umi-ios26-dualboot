"""M18 scheduler build checks using synthetic input only."""
from pathlib import Path
import unittest
from unittest.mock import patch

from tools import build_umi_platform as platform, build_xnu_probe as xnu


class M18SchedulerBuild(unittest.TestCase):
    def test_reject_other_profiles_before_build(self):
        for key in ("virt", "m12", "m13", "m14", "m15", "m16", "m17"):
            with self.subTest(conflict=key):
                flags = {"m18": True, key: True}
                with self.assertRaisesRegex(ValueError, "one diagnostic"):
                    platform.build(None, None, None, **flags)
                with self.assertRaises(ValueError):
                    xnu.compile_component(None, Path("umi26_irq.c"), None, None, "machine_routines", **flags)

    def test_reject_unrelated_compilation_units(self):
        for src, template in (("start.s", "start"), ("kern_mib.c", "kern_mib"),
                              ("kern_trustcache.c", "kern_trustcache"), ("umi26_irq.c", "IOService")):
            with self.subTest(src=src), self.assertRaises(ValueError):
                xnu.compile_component(None, Path(src), Path("."), None, template, m18=True)

    def test_scheduler_hooks(self):
        anchors = ("\tload_context(thread);", "\tsched_startup();", "\t(void) spllo();")
        text = "\nkernel_bootstrap(void)\n{\n" + "\n".join(anchors) + "\n\ttrust_cache_runtime_init();\n}"
        with self.assertRaisesRegex(ValueError, "unexpected UMI scheduler"):
            platform.instrument_scheduler(text.encode(), m18=True)

        # Exercise hook placement without storing any of the pinned XNU source.
        with patch.object(platform, "hashlib") as fixture:
            fixture.sha256.return_value.hexdigest.return_value = (
                "da7e211b68215dc2ecb33d2bfafea79f878d20019975a44b90065c3b4d61d331")
            with self.assertRaises(ValueError):
                platform.instrument_scheduler(text.encode(), m17=True, m18=True)
            for anchor in anchors:
                for replacement in ("", anchor + "\n" + anchor):
                    with self.subTest(anchor=anchor, replacement=replacement), self.assertRaises(ValueError):
                        platform.instrument_scheduler(text.replace(anchor, replacement).encode(), m18=True)
            output = platform.instrument_scheduler(text.encode(), m18=True)
        self.assertNotIn("umi26_m17_", output)
        self.assertNotIn("umi26_m16_", output)
        events = ("\tumi26_m18_boot_thread(thread);", anchors[0], anchors[1],
                  "\tumi26_m18_scheduled();", anchors[2], "\tumi26_m18_after_spllo();",
                  "\ttrust_cache_runtime_init();")
        for event in events:
            self.assertEqual(output.count(event), 1)
        offsets = [output.index(event) for event in events]
        self.assertEqual(offsets, sorted(offsets))
