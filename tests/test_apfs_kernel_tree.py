"""Trace and build boundaries of the three-level APFS QEMU root."""
from collections import Counter
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import build_umi_platform, probe_efi_m12 as probe

ROOT = Path(__file__).resolve().parents[1]


def trace(mode):
    targets = probe.trace_points(True, volume_probe=True, root_probe=True, tree=True)
    events = probe.root_events(mode, tree=True)
    stats = Counter(k for _, k in events)
    stats.update(dict(zip(targets[:11], (1, 1200, 1, 2410, 1200, 1200, 1210, 0, 0, 0, 2288))))
    lines = [f"ROOT-ORDER {worker} {name}" for worker, name in events]
    lines += [f"M18-TRACE {key} {stats[key]}" for key in (*targets, "missed")]
    return ("\n".join(lines) + "\n").encode()


def verify(output, mode):
    return probe.check_trace(output, 1205, True, mode=mode, volume_probe=True,
                             apfs=True, root_probe=True, tree=True)


class TreeTrace(unittest.TestCase):
    def test_profile_boundaries(self):
        for opts in ({"volume_probe": True}, {"root_probe": True},
                     {"volume_probe": True, "root_probe": True, "sibling": True}):
            with self.subTest(**opts), self.assertRaises(ValueError):
                probe.trace_points(True, tree=True, **opts)
        with self.assertRaises(ValueError):
            probe.volume_requests(2, tree=True)
        with self.assertRaises(ValueError):
            probe.volume_record(b"", 2, True, True, sibling=True, tree=True)

    def test_path_and_sector_counts(self):
        for mode, requests, length, total in ((2, 181, 13500, 899550), (8, 2, 0, 0), (9, 175, 0, 0)):
            with self.subTest(mode=mode):
                log = trace(mode)
                c = verify(log, mode)
                self.assertLess(log.count(b"ROOT-ORDER"), 1152)
                self.assertEqual(c["_umi26_volume_read_sector"], requests)
                self.assertEqual(c["_buf_biodone"], requests)
                for name, good in (("_namei", 5), ("_VNOP_LOOKUP", 13), ("_vnode_create", 10),
                                   ("_VNOP_READ", 9), ("_uiomove", 6), ("_VFS_START", 1)):
                    self.assertEqual(c[name], good if mode == 2 else 0)
                row = (0x21544F4F52494D55, 0 if mode == 2 else 14, 255, requests, requests,
                       requests * 4096, length, total)
                receipt = ("VOLUME" + "".join(f" {n:016X}" for n in row) + "\r\n").encode()
                self.assertEqual(probe.volume_record(receipt, mode, True, True, tree=True), row[1:])
                if mode != 8:
                    with self.assertRaises(ValueError):
                        probe.volume_record(receipt, mode, True, True)
        with self.assertRaises(ValueError):
            verify(trace(2).replace(b"ROOT-ORDER 1 _VNOP_READ\n", b"", 1), 2)
        with self.assertRaises(ValueError):
            verify(trace(8), 9)

    def test_bad_image_rejected_before_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tree.apfs"
            with path.open("wb") as out:
                out.truncate(4522 * 4096)
            with self.assertRaises(ValueError):
                build_umi_platform.stage_apfs_fixture(path, Path(tmp), True)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    @unittest.skipUnless(os.environ.get("UMI26_TEST_APFS_TREE") and shutil.which("clang"),
                         "requires clang and UMI26_TEST_APFS_TREE")
    def test_kernel_reader_all_paths_and_faults(self):
        disk = Path(os.environ["UMI26_TEST_APFS_TREE"])
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "walk.exe"
            with self.assertRaises(ValueError):
                build_umi_platform.stage_apfs_fixture(disk, Path(tmp))
            subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-I", ROOT / "kernel", ROOT / "tests/umi26_tree.c", "-o", exe], check=True)
            subprocess.run([exe, disk], check=True)
