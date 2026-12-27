import os
from pathlib import Path
import platform
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import prepare_umi_xnu as stage
from tools import report_umi_xnu as report
from tools import sign_linux_setup as host


def macho(kind=1, cpu=0x0100000C):
    return struct.pack("<10I", 0xFEEDFACF, cpu, 0, kind, 1, 8, 0, 0, 1, 8)


class NativeBuildTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_objects_dont_imply_kernel(self):
        d = self.root / "RELEASE_ARM64_UMI/pexpert/RELEASE"
        d.mkdir(parents=True)
        (d / "pe_init.o").write_bytes(macho())
        (d / "umi26_board.o").write_bytes(macho(cpu=7))
        (d / "umi26_early.o").write_bytes(macho()[:32])
        (d / "fake.cpo").write_bytes(macho(2))
        counts, missing, linked = report.report(self.root)
        self.assertEqual(dict(counts), {"pexpert": 1})
        self.assertEqual(missing, ["umi26_board.o", "umi26_early.o"])
        self.assertFalse(linked)
        (self.root / "mach.release.umi").write_bytes(macho(2))
        self.assertTrue(report.report(self.root)[2])

    def test_unreviewed_interfaces_rejected(self):
        header = self.root / next(iter(stage.INTERFACES))
        header.parent.mkdir()
        header.write_text("changed")
        with self.assertRaises(ValueError):
            stage.add_interfaces(self.root, self.root)
        self.assertFalse((self.root / "EXTERNAL_HEADERS").exists())

    def test_manifest_ignores_old_objects_and_handles_continuations(self):
        build = self.root / "RELEASE_ARM64_UMI"
        for name in report.COMPONENTS:
            folder = build / name / "RELEASE"
            folder.mkdir(parents=True)
            (folder / "Makefile").write_text("OBJS=\n")
        folder = build / "osfmk/RELEASE"
        (folder / "Makefile").write_text("OBJS=start.o " + chr(92) + "\n pmap.o\n")
        for name in ("start.o", "stale.o"):
            (folder / name).write_bytes(macho())
        for name in report.EXTRA:
            (build / name).write_bytes(macho())
        out = self.root / "files.txt"
        self.assertEqual(report.inventory(self.root, filelist=out), [folder / "pmap.o"])
        self.assertEqual(out.read_text().splitlines(), [str(folder / "start.o")])
        with self.assertRaises(FileExistsError):
            report.inventory(self.root, filelist=out)

    def test_patch_context_must_match_once(self):
        p = self.root / "src"
        p.write_text("anchor anchor")
        for name in ("missing", "anchor"):
            with self.assertRaises(ValueError):
                stage.edit(p, name, "changed")
        self.assertEqual(p.read_text(), "anchor anchor")

    def test_reject_macho_and_non_setup_targets(self):
        p = self.root / "SETUP/config/config"
        p.parent.mkdir(parents=True)
        p.write_bytes(macho() * 2)
        with patch.object(platform, "system", return_value="Linux"), \
                patch.object(platform, "machine", return_value="x86_64"):
            for name in ("config", "../../other", "mach.release.umi"):
                with self.assertRaises(ValueError):
                    host.tool_path(self.root, name)

    @unittest.skipUnless(platform.system() == "Linux" and platform.machine() == "x86_64"
                         and Path("/usr/bin/openssl").is_file(), "Linux host signing test")
    def test_real_linux_signatures(self):
        public = self.root / "pub.pem"
        private = self.root / "key.pem"
        host.openssl("genpkey", "-algorithm", "EC", "-pkeyopt",
                     "ec_paramgen_curve:prime256v1", "-out", private)
        host.openssl("pkey", "-in", private, "-pubout", "-out", public)
        for name in host.TOOLS:
            p = self.root / "SETUP" / name / name
            p.parent.mkdir(parents=True)
            p.write_bytes(Path("/usr/bin/true").read_bytes())
            host.sign(host.tool_path(self.root, name), private, public)
        with patch.dict(os.environ, OBJROOT=str(self.root), UMI_HOST_PUBLIC=str(public)):
            host.main(["--verify-all"])
        p.write_bytes(p.read_bytes() + b"changed")
        with self.assertRaises(subprocess.CalledProcessError):
            host.verify(p, public, p.with_suffix(".sig"))
