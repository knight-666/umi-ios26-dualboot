import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools import check_publication as scan


class PublicationTests(unittest.TestCase):
    def test_reviewed_paths(self):
        self.assertIsNone(scan.inspect("docs/notes.md", "小米 10".encode()))
        for name in ("local/test.h", "kernel/IOKit.sdk/header.h", "loader/identity.h",
                     "kernel/fw.bin", "loader/umi26_labels.h", "docs/release.zip",
                     "kernel/DriverKit/test.h", "kernel/touch_fw.h", "kernel/umi26_apfs_fixture.h"):
            with self.subTest(name=name):
                self.assertIsNotNone(scan.inspect(name, b"dummy"))

    def test_disguised_payloads(self):
        for payload in (b"ANDROID!" + b"x", b"0x81," * 40, b"a\0b", b"a" * (scan.LIMIT + 1),
                        b"version https://git-lfs.github.com/spec/v1", b"\xff", b"[123]=42,\n" * 40,
                        b"iig(" + b"DriverKit-1) generated from example.iig",
                        b"Copy" + b"right (c) Apple Inc."):
            self.assertIsNotNone(scan.inspect("kernel/test.h", payload))

    def test_private_data(self):
        for value in (b"gh" + b"p_" + b"x" * 30, b"-" * 5 + b"BEGIN PRIVATE KEY" + b"-" * 5,
                      b"IMEI: " + b"0" * 15, b"serialno=" + b"1" * 12,
                      b"C:" + b"\\Users\\" + b"example\\data"):
            self.assertIsNotNone(scan.inspect("docs/report.md", value))

    def test_uploads(self):
        for value in (b"uses: actions/upload-artifact@v4", b"gh release create v1",
                      b"uses: actions/cache@v4"):
            self.assertIsNotNone(scan.inspect(".github/workflows/build.yml", value))

    def test_staged_and_removed_secret(self):
        # Simulate a contributor cleaning a file after it was staged, then
        # deleting it in a later commit. Neither operation removes the old blob.
        with tempfile.TemporaryDirectory() as tmp:
            env = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}

            def run(*args, success=True):
                proc = subprocess.run(args, cwd=tmp, env=env, capture_output=True)
                self.assertEqual(proc.returncode, 0 if success else 1, proc.stderr)
                return proc.stdout

            def git(*args):
                run("git", "-c", "user.name=Example", "-c", "user.email=test@example.invalid",
                    "-c", "core.hooksPath=.nohooks", "-c", "commit.gpgSign=false", *args)

            git("init", "-q")
            path = Path(tmp, "README.md")
            marker = b"gh" + b"p_" + b"x" * 30
            path.write_bytes(marker)
            git("add", "README.md")
            path.write_bytes(b"clean")
            cmd = (sys.executable, str(Path(scan.__file__).resolve()))
            self.assertNotIn(marker, run(*cmd, success=False))
            git("commit", "-qm", "first")
            git("add", "README.md")
            git("commit", "-qm", "second")
            run(*cmd)
            result = run(*cmd, "--history", success=False)
            self.assertIn(b"flagged 1", result)
            self.assertNotIn(marker, result)
