"""Test private byte buffers before XNU trust initialization in QEMU virt.

Compare an optional local parser at compile time only. Never include it in
the guest. Use only a trusted virt-irq report and matching local XNU tree.
"""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile

if __package__:
    from . import probe_bsd_boot as boot
    from .build_xnu_probe import ROOT, compile_component
    from .link_umi_core import linker_options
    from .ram_executable import standalone
else:
    import probe_bsd_boot as boot
    from build_xnu_probe import ROOT, compile_component
    from link_umi_core import linker_options
    from ram_executable import standalone

mm = boot.mm
require = mm.require
OLD = {"_KHEAP_DATA_BUFFERS", "___zone_site_register"}
HEAP, ALLOC, FREE = "_KHEAP_DATA_PRIVATE", "_kalloc_ext", "_kfree_ext"
NEW = {HEAP, ALLOC, FREE}
START, CYCLE, COUNTS = "_umi26_heap_probe", "_umi26_heap_cycle", "_umi26_heap_counts"
SIZES = (1, 16, 256, 4096, 4097, 16384, 16385) * 2
PARSER = "342e276410dbc80cbe735681279b8280d1f19375db59a47ac1a8ec1240b60d6d"
COMPAT = "6d517897a0f0ddf38cac0cc484969d35e8d5479778dc57ed2098141f2c141adb"


def names(nm, path, flags):
    return set(subprocess.check_output([nm, flags, path], text=True).splitlines())


def compare(old, new, core):
    require(old - core == OLD and {ALLOC, FREE} <= old, "unexpected original dependencies")
    require(NEW <= new and not new & OLD and new <= core, "unresolved parser imports")
    return len(old), len(new)


def check_parser(tree, source, original, report, nm):
    with tempfile.TemporaryDirectory() as where:
        tmp = Path(where)
        for name, path, digest in (("parser.cpp", source, PARSER),
                                   ("xnu_clang_compat.h", tree.parent / "deps/hostinc/xnu_clang_compat.h", COMPAT)):
            data = path.read_bytes()
            require(hashlib.sha256(data).hexdigest() == digest, "unknown input for parser comparison")
            (tmp / name).write_bytes(data)
        compile_component(tmp, tmp / "parser.cpp", tree, tmp, "OSDictionary")
        deps = (tmp / "parser.d").read_text().split()
        require(all(str(tree / "BUILD/obj/EXPORT_HDRS/osfmk/kern" / name) in deps
                    for name in ("kalloc.h", "zalloc.h")), "wrong allocator headers")
        obj = tmp / "parser.o"
        require(names(nm, original, "-gUj") == names(nm, obj, "-gUj") and
                len(names(nm, obj, "-gUj")) == 3, "unexpected parser definitions")
        before, after = compare(names(nm, original, "-guj"), names(nm, obj, "-guj"),
                                names(nm, report / "umi-core.o", "-gUj"))
    print(f"Parser imports: {before} -> {after}. Missing names: 2 -> 0. Object discarded.", flush=True)


class Monitor:
    # The allocator breakpoints are armed only inside the dedicated probe.
    points = {START, CYCLE}
    split = boot.EXPECTED.index("_umi26_trust_sample")
    sequence = (boot.EXPECTED[:split] + (START,) +
                (CYCLE, ALLOC, "return alloc", FREE) * len(SIZES) + boot.EXPECTED[split:])

    def __init__(self):
        self.index = 0
        self.pending = None
        self.buffer = None

    def check(self, cpu, syms, name, points):
        if name == START:
            require(cpu.read(syms[COUNTS], 20) == bytes(20), "nonzero initial result")
            for item in (ALLOC, FREE):
                addr = syms[item]
                require(cpu.packet(f"Z1,{addr:x},4") == "OK", "cannot monitor heap")
                points[addr] = item
        elif name == CYCLE:
            require(cpu.reg(0) + 1 == SIZES[self.index] and
                    cpu.reg(1) == self.index % 7 + self.index // 7, "unexpected buffer case")
        elif name == ALLOC:
            require(cpu.reg(0) == syms[HEAP] and cpu.reg(1) == SIZES[self.index], "wrong allocation")
            pc = cpu.reg(30)
            require(pc not in points and pc % 4 == 0 and syms[CYCLE] < pc < syms[CYCLE]+512,
                    "unexpected allocation caller")
            require(cpu.packet(f"Z1,{pc:x},4") == "OK", "cannot monitor allocation result")
            self.pending = pc
        elif name == FREE:
            require(self.buffer and cpu.reg(0) == syms[HEAP] and cpu.reg(1) == self.buffer
                    and cpu.reg(2) == SIZES[self.index], "wrong free")
            self.buffer = None
            self.index += 1
            if self.index == len(SIZES):
                for item in (ALLOC, FREE):
                    addr = syms[item]
                    require(cpu.packet(f"z1,{addr:x},4") == "OK", "cannot retire heap watch")
                    del points[addr]
        elif name in ("_umi26_trust_sample", "_panic"):
            expected = (len(SIZES), sum(SIZES), len(SIZES), 0, 4)
            require(self.index == len(SIZES) and not self.pending and not self.buffer and
                    struct.unpack("<5I", cpu.read(syms[COUNTS], 20)) == expected,
                    "incomplete buffer check or different consumer version")

    def returned(self, cpu, event):
        require(event == "return alloc" and self.pending and cpu.reg(32) == self.pending and cpu.reg(0),
                "missing allocation result")
        require(cpu.packet(f"z1,{self.pending:x},4") == "OK", "cannot retire return watch")
        self.buffer = cpu.reg(0)
        self.pending = None


def build(tree, report, tmp, ld, nm):
    build_dir = tree / "BUILD/obj/RELEASE_ARM64_UMI"
    (tmp / "umi_heap.c").write_bytes((ROOT / "tests/umi_heap.c").read_bytes())
    (tmp / "umi26_trust_abi.h").write_bytes((ROOT / "kernel/umi26_trust_abi.h").read_bytes())
    compile_component(tmp, tmp / "umi_heap.c", tree, tmp, "kern_trustcache", virt=True)
    probe = tmp / "umi_heap.o"
    require(names(nm, probe, "-guj") == NEW, "unexpected scratch test dependencies")
    link_virt(build_dir, report, tmp, ld, nm, [probe])


def link_virt(build_dir, report, tmp, ld, nm, probes):
    """Link disposable diagnostic objects alongside a trusted virt-irq build."""
    require(probes and all(p.parent == tmp and p.suffix == ".o" and p.is_file()
                           and not p.is_symlink() for p in probes), "unexpected test objects")
    manifest, core = tmp / "objects.list", tmp / "umi-core.o"
    inputs = (report / "objects.list").read_text().splitlines()
    require(inputs and all(Path(p).is_absolute() and Path(p).is_file() for p in inputs),
            "invalid virt report")
    manifest.write_text("\n".join([*inputs, *map(str, probes), ""]))
    linker = [ld, "-arch", "arm64"]
    subprocess.run(linker + ["-r", "-filelist", manifest, "-o", core], cwd=build_dir, check=True)
    standalone(linker, nm, build_dir, tmp, linker_options(build_dir), manifest, core)


def run(args):
    tree, report = args.tree.resolve(), args.report.resolve()
    require(bool(args.parser) == bool(args.original), "need both original parser and source")
    if args.parser:
        check_parser(tree, args.parser, args.original, report, args.nm)
    code = mm.secondary_code(args.loader.read_bytes())
    with tempfile.TemporaryDirectory() as where:
        tmp = Path(where).resolve()
        build(tree, report, tmp, args.ld, args.nm)
        for label in ("direct", "combined"):
            path = tmp / "standalone" / (label + ".macho")
            lines = subprocess.check_output([args.nm, path], text=True).splitlines()
            syms, end = boot.symbols_from(lines, Monitor.points | NEW | {COUNTS})
            for mib in (2047, 6335):
                size = mib << 20
                ram, efi, _ = mm.prepare(path.read_bytes(), syms, size, code, virt=True)
                with mm.guest_session(args.qemu, ram, efi, size, True) as cpu:
                    boot.observe(cpu, syms, end, ram, monitor=Monitor())
                print(f"PASS {label} {mib} MiB: {len(SIZES)} private buffers, {sum(SIZES)} bytes", flush=True)
    print("BLOCKED: Image4 and AMFI absent. No provider loaded or policy changed.")
    return 3


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tree", type=Path)
    cli.add_argument("report", type=Path)
    cli.add_argument("--parser", type=Path)
    cli.add_argument("--original", type=Path)
    cli.add_argument("--ld", required=True)
    cli.add_argument("--loader", required=True, type=Path)
    cli.add_argument("--nm", default="llvm-nm")
    cli.add_argument("--qemu", default="qemu-system-aarch64")
    raise SystemExit(run(cli.parse_args()))
