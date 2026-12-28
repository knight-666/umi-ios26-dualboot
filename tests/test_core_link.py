from pathlib import Path
import tempfile
import unittest

from tools.link_umi_core import linker_options, profile, with_buttons
from tools.build_umi_buttons import hook_bsd
from tools.umi_touch import adapt


class CoreLinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.flags = self.root / ".LDFLAGS"
        self.base = ("-Wl,-e,__start -Wl,-static -Wl,-image_base,0xfffffff007004000 "
                     f"-Wl,-alias_list,{self.root}/all-alias.exp "
                     f"-Wl,-exported_symbols_list,{self.root}/all-kpi.exp")

    def test_full_export_and_alias_lists_retained(self):
        self.flags.write_text(self.base + "\0")
        result = linker_options(self.root)
        for option, name in (("-alias_list", "all-alias.exp"), ("-exported_symbols_list", "all-kpi.exp")):
            self.assertEqual(Path(result[result.index(option) + 1]), self.root / name)

    def test_buttons_require_matching_startup(self):
        original = self.root / "bsd/RELEASE/bsd_init.o"
        board = self.root / "board"
        paths = [original, self.root / "other.o"]
        self.assertEqual(with_buttons(paths, self.root, board),
                         [board / "bsd_init.o", paths[1], board / "umi26_buttons.o"])
        self.assertEqual(paths[0], original)
        for bad in ([], [original, original], paths + [board / "umi26_buttons.o"]):
            with self.assertRaises(ValueError):
                with_buttons(bad, self.root, board)
        with self.assertRaises(ValueError):
            hook_bsd(b"\tbsd_utaskbootstrap();")

    def test_touch_uses_button_bus_and_both_power_objects(self):
        original = self.root / "bsd/RELEASE/bsd_init.o"
        board = self.root / "board"
        names = ["bsd_init.o", "umi26_buttons.o", "umi26_touch.o", "umi_rpmh.o", "umi_touch_boost.o"]
        self.assertEqual(with_buttons([original], self.root, board, True),
                         [board / name for name in names])
        for name in names[1:]:
            with self.assertRaises(ValueError):
                with_buttons([original, self.root / name], self.root, board, True)

    def test_touch_rejects_unrecognized_source_before_adapting(self):
        source = self.root / "devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev"
        source.mkdir(parents=True)
        (source / "umi_touch.c").write_text("unknown driver revision")
        with self.assertRaisesRegex(ValueError, "unexpected UMI source"):
            adapt(self.root)

    def test_fail_on_layout_changes(self):
        for flags in (self.base.replace("__start", "_test"), self.base.replace("all-kpi", "other"),
                      self.base.replace("-Wl,-static", ""), self.base + " -Wl,-undefined,dynamic_lookup",
                      self.base + " -Wl,-e,__start", self.base + " -Wl,-sectcreate,a,b,other"):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.flags.write_text(flags)
                linker_options(self.root)

    def test_combining_objects_can_change_names_but_not_dependency_types(self):
        path = self.root / "link.log"
        text = ('Undefined symbols for architecture arm64:\n'
                '  "_platform", referenced from:\n'
                '      _init in board.o\n'
                'ld: symbol(s) not found for architecture arm64\n')
        path.write_text(text)
        first = profile(path)
        path.write_text(text.replace("board.o", "umi-core.o"))
        self.assertEqual(profile(path), first)
        path.write_text(text.replace("_init in board.o", "-exported_symbol[s_list] command line option"))
        self.assertNotEqual(profile(path), first)
