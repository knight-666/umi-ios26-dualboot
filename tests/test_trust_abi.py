"""Offline ABI diagnostics. These tests supply no verification services."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.probe_trust_abi import FIELDS, HEADERS, REPORT, measure, read_report, report


class TrustAbiTests(unittest.TestCase):
    def test_report_length_and_byte_order(self):
        raw = REPORT.pack(*range(len(FIELDS)))
        self.assertEqual(raw[4:8], b"\1\0\0\0")
        self.assertEqual(read_report(raw)["checkRuntimeForUUID offset"], len(FIELDS) - 1)
        for data in (b"", raw[:-1], raw + b"\0"):
            with self.assertRaises(ValueError):
                read_report(data)

    def test_unchanged_outer_version_is_insufficient(self):
        target = dict.fromkeys(FIELDS, 0)
        target.update({"AMFI version": 7, "TrustCache version": 4,
                       "TrustCache bytes": 128, "checkRuntimeForUUID offset": 96})
        for key, value in (("TrustCache version", 3), ("TrustCache bytes", 120),
                           ("checkRuntimeForUUID offset", 88)):
            with self.subTest(key=key), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(report(target, {**target, key: value}), 3)
                self.assertIn(key, out.getvalue())

    def test_equal_layout_does_not_claim_verification(self):
        values = dict.fromkeys(FIELDS, 0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(report(values, values), 0)
        self.assertIn("signature validation untested", out.getvalue())

    def test_wrong_include_precedence_rejected(self):
        def wrong_headers(tmp, src, tree, inc, template):
            self.assertEqual(template, "kern_trustcache")
            self.assertEqual((inc / HEADERS[0]).read_bytes(), b"header")
            (tmp / "umi_layout.d").write_text(" ".join(str(tree / name) for name in HEADERS))

        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            for name in HEADERS:
                (tree / name).parent.mkdir(parents=True)
                (tree / name).write_bytes(b"header")
            with patch("tools.probe_trust_abi.compile_component", wrong_headers), \
                    self.assertRaisesRegex(ValueError, "wrong interface"):
                measure(tree, tree)
