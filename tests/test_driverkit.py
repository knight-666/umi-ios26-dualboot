import hashlib
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from tools import check_link_inputs, link_gaps
from tools.rebuild_driverkit import unpack


class DriverKitTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.zip = self.root / "src.zip"
        self.names = {"IOService", "TestDextRematch"}

    def pack(self, extra=False, corrupt=False):
        lines = []
        with ZipFile(self.zip, "w") as z:
            for name in self.names:
                for suffix in (".h", ".iig.cpp"):
                    f = name + suffix
                    body = f.encode()
                    z.writestr(f, body)
                    h = hashlib.sha256(b"changed" if corrupt else body).hexdigest()
                    lines.append(f"{h}  {f}\n")
            if extra:
                z.writestr("../other.h", "unrelated")
            z.writestr("SHA256SUMS", "".join(lines))
        return hashlib.sha256(self.zip.read_bytes()).hexdigest()

    def test_output_layout_and_no_overwrite(self):
        digest = self.pack()
        dest = self.root / "new"
        unpack(self.zip, digest, self.names, dest)
        self.assertTrue((dest / "DriverKit/IOService.iig.cpp").is_file())
        self.assertTrue((dest / "Tests/TestServices/TestDextRematch.h").is_file())
        with self.assertRaises(FileExistsError):
            unpack(self.zip, digest, self.names, dest)

    def test_untrusted_zip_rejected(self):
        for extra, corrupt in ((False, False), (True, False), (False, True)):
            digest = self.pack(extra, corrupt)
            with self.assertRaises(ValueError):
                unpack(self.zip, digest if extra or corrupt else "0" * 64, self.names, self.root / "new")
        self.assertFalse((self.root / "other.h").exists())

    def test_export_requirements_still_count(self):
        log = self.root / "link.log"
        log.write_text('Undefined symbols for architecture arm64:\n'
                       '  "_pmap_create", referenced from:\n'
                       '      _task_create in task.o\n'
                       '  "_other", referenced from:\n'
                       '     -exported_symbol[s_list] command line option\n'
                       'ld: symbol(s) not found for architecture arm64\n')
        self.assertEqual(link_gaps.unresolved(log),
                         {"_pmap_create": (False, ["task.o"]), "_other": (True, [])})
        self.assertEqual(link_gaps.category("_pmap_create"), "pmap")
        self.assertEqual(link_gaps.category("_sptm_gen3dart_map"), "gen3dart")
        self.assertEqual(link_gaps.category("__ZTV26IOUnifiedAddressTranslator"),
                         "IOUnifiedAddressTranslator")

    def test_incomplete_log_is_not_success(self):
        log = self.root / "link.log"
        log.write_text("Undefined symbols for architecture arm64:\n")
        with self.assertRaises(ValueError):
            link_gaps.unresolved(log)

    def test_compare_archive_and_exports(self):
        gaps = {"_a": (False, ["a.o"]), "_b": (True, [])}
        refs = {"_a": {"a.o"}}
        self.assertEqual(check_link_inputs.reconcile(gaps, refs, {}, {"_b"}),
                         {"object": 1, "export only": 1})
        for imports, defs, exports in ((refs, {}, set()), ({}, {}, {"_b"}),
                                       (refs, {"_a": {"new.o"}}, {"_b"})):
            with self.assertRaises(ValueError):
                check_link_inputs.reconcile(gaps, imports, defs, exports)

    def test_replacement_dependencies(self):
        refs = {"_umi26_check_early": {"pe_init.o"}}
        defs = {"_umi26_check_early": {"board.o"}, "_helper": {"common.o"}}
        board = {"board.o": ({"_helper": {"board.o"}}, {"_umi26_check_early": {"board.o"}})}
        self.assertEqual(check_link_inputs.check_board(refs, defs, board), (1, 1))
        with self.assertRaises(ValueError):
            check_link_inputs.check_board({}, defs, board)
        defs.pop("_helper")
        with self.assertRaises(ValueError):
            check_link_inputs.check_board(refs, defs, board)
        defs["_other"] = {"board.o"}
        with self.assertRaises(ValueError):
            check_link_inputs.check_board(refs, defs, board)
