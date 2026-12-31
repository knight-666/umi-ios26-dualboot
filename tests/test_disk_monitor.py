"""Independent host checks for the QEMU XNU synthetic disk run."""
from pathlib import Path
import unittest

from tools import build_umi_platform, build_xnu_probe
from tools.probe_efi_m12 import check_trace, disk_record, probe, trace_points


def frame(*values):
    return ("DISK " + " ".join(f"{v:016X}" for v in values) + "\r\n").encode()


class DiskMonitor(unittest.TestCase):
    def test_exact_disk_status_and_case(self):
        records = {
            2: (0, 136, 17, 3342336, 153, 153, 0),
            5: (1, 135, 17, 3338240, 153, 153, 1),
            6: (2, 136, 16, 3342336, 153, 153, 139),
        }
        for mode, result in records.items():
            values = (0x214b534944494d55,) + result
            data = frame(*values)
            self.assertEqual(disk_record(data, mode), result)
            for other in (2, 5, 6, 7):
                if mode != other:
                    with self.assertRaises(ValueError):
                        disk_record(data, other)
            for invalid in (data + data, data[:-2], data.lower(), b"", data[1:]):
                with self.assertRaises(ValueError):
                    disk_record(invalid, mode)
            for n in range(len(values)):
                damaged = list(values)
                damaged[n] ^= 1
                with self.assertRaises(ValueError):
                    disk_record(frame(*damaged), mode)

    def test_expect_both_workers_and_switches(self):
        points = trace_points(True, True)
        base = dict(zip(points, (1, 1200, 1, 2471, 1200, 1200, 1204, 0, 0, 0, 601, 153, 153)))
        base["missed"] = 0

        def verify(values):
            data = "".join(f"M18-TRACE {name} {n}\n" for name, n in values.items())
            return check_trace(data.encode(), 1204, True, True)

        self.assertEqual(verify(base), base)
        for field in ("_umi26_disk_read", "_umi26_disk_check", "missed", "_bsd_init", "_panic"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify(dict(base, **{field: base[field] + 1}))

    def test_requires_paired_m18(self):
        for options in ({}, {"m18": True}, {"paired": True, "m17": True}):
            with self.assertRaisesRegex(ValueError, "disk probe"):
                build_umi_platform.build(None, None, None, disk_probe=True, **options)
            with self.assertRaisesRegex(ValueError, "disk probe"):
                build_xnu_probe.compile_component(None, Path("umi26_irq.c"), None, None,
                                                  "machine_routines", disk_probe=True, **options)
        for options in ({"m17": True}, {"m18": True, "soak": True}):
            with self.assertRaisesRegex(ValueError, "disk probe"):
                probe(None, None, None, None, None, disk_probe=True, **options)
