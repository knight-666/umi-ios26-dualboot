"""Compile an isolated generic UMI RAM platform experiment. No image output."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from .build_xnu_probe import ROOT, compile_component
    from .build_umi_buttons import PIN
else:
    from build_xnu_probe import ROOT, compile_component
    from build_umi_buttons import PIN


def trust_source(data):
    """Only enlarge backing storage in the local non-monitor XNU translation unit."""
    if hashlib.sha256(data).hexdigest() != "3d33000984455d22459401bfae80f0d61d4847e0c403a62a44d1b662cb544ae2":
        raise ValueError("expected XNU 12377.121.6 kern_trustcache.c")
    text = data.decode()
    name = "trust_cache_mut_rt_storage"
    decl = "TrustCacheMutableRuntime_t " + name + ";"
    if text.count(name) != 2 or text.count(decl) != 1 or text.count("&" + name) != 1:
        raise ValueError("unexpected mutable trust cache storage references")
    return text.replace(decl, '#include "umi26_trust_storage.h"').replace(
        "&" + name, "&umi26_trust_workspace.value")


def check_trust_code(tmp, original, rebuilt):
    """Reject changes to the original object's unrelocated instruction bytes."""
    def instructions(obj, name):
        subprocess.run(["llvm-objcopy", "--dump-section", "__TEXT,__text=" + name,
                        obj, "unused.o"], cwd=tmp, check=True)
        return (tmp / name).read_bytes()

    baseline = instructions(original, "before.text")
    if not baseline or instructions(rebuilt, "after.text") != baseline:
        raise ValueError("trust cache instructions changed, review compiler configuration")
    print(f"Trust cache: {len(baseline)} original instruction bytes preserved")


def mib_source(data):
    """No Apple production fuse on UMI. Preserve the query but report unavailable."""
    if hashlib.sha256(data).hexdigest() != "44c4406e8b18c35f5fcc6a6b6013db4121e7b6913a758fe824fee15e95a4b8f7":
        raise ValueError("expected XNU 12377.121.6 kern_mib.c")
    text = data.decode()
    # Only inside this private build of the UMI translation unit.
    begin = text.index("// fail-safe: assume we are dev fused")
    end = text.index("SYSCTL_EXTENSIBLE_NODE", begin)
    text = text[:begin] + """#if !defined(ARM64_BOARD_CONFIG_UMI) || defined(APPLE_ARM64_ARCH_FAMILY)
#error "UMI diagnostic only"
#endif

""" + text[end:]
    start = text.index("sysctl_hw_engineering_sample(")
    start = text.index("\n{", start) + 2
    end = text.index("\n}", start)
    text = text[:start] + "\n\t(void)req;\n\treturn ENOTSUP;" + text[end:]
    lines = [s for s in text.splitlines() if "ml_device_is_prod_fused(" in s]
    if len(lines) != 1 or not lines[0].strip().startswith("eng_sample_dev_fused = "):
        raise ValueError("unexpected fuse consumer")
    return text.replace(lines[0] + "\n", "")


def instrument(data):
    if hashlib.sha256(data).hexdigest() != "dd10c4f5cf96b8e64c46a43ba795f3138bba76e15ea47febad189f23a96b9b8d":
        raise ValueError("unexpected prepared UMI start.s")
    text = data.decode()
    # x9 and x10 are scratch here. The second site is cold boot only, still
    # on the identity mapping. Neither site needs a stack or a C function.
    for stage, anchor in enumerate(("// Invalidate all entries in the bootstrap page tables",
                                    "// Return to arm_init()"), 1):
        if text.count(anchor) != 1:
            raise ValueError("ambiguous cold boot progress site")
        sequence = [
            "adrp x9, EXT(umi26_live)@page",
            "add x9, x9, EXT(umi26_live)@pageoff",
            f"mov w10, #{stage * 16}", "str w10, [x9, #128]",
            "add x10, x9, #128", "dc cvac, x10", "dsb sy",
            f"mov x10, #{stage}", "str x10, [x9, #8]", "dc cvac, x9", "dsb sy",
        ]
        text = text.replace(anchor, "\n\t".join(sequence + [anchor]))
    return text


def virtual_timer(data):
    if hashlib.sha256(data).hexdigest() != "a1eb04ef6e17b597fbfedc41ff84558dcda18768fdb4f59f0dda242f9267800e":
        raise ValueError("unexpected UMI machine routines")
    text = data.decode()
    start = text.index("/* disable the physical timer")
    end = text.index("\n}", start)
    if text.count('"CNTP_CTL_EL0"') != 1 or "HAS_APPLE_GENERIC_TIMER" not in text[start:end]:
        raise ValueError("unexpected physical timer access")
    return text[:start] + """__asm__ volatile("isb" ::: "memory");
#ifdef UMI26_QEMU_VIRT
    extern void umi26_irq_selftest(void);
    umi26_irq_selftest();
#endif""" + text[end:]


def diskless_service(data):
    """No IOMedia class exists in the standalone build. Preserve hiding state
    and defer publication when there is nothing to enumerate."""
    if hashlib.sha256(data).hexdigest() != "8f08ead991b7daf25a0d67344e4ea2de1a9807c04f97723f76857a1869622e72":
        raise ValueError("unexpected IOService source")
    text = data.decode()
    anchor = "\tassert(iomediaClass);"
    if text.count(anchor) != 1 or text.index(anchor) < text.index("IOService::publishHiddenMedia("):
        raise ValueError("unexpected media class check")
    return text.replace(anchor, "\tif (!iomediaClass) return;\n" + anchor)


def instrument_scheduler(data, *, m17=False, m18=False):
    """Add three diagnostic calls in a temporary copy of the pinned local source."""
    if m17 and m18:
        raise ValueError("choose one scheduler profile")
    if hashlib.sha256(data).hexdigest() != "da7e211b68215dc2ecb33d2bfafea79f878d20019975a44b90065c3b4d61d331":
        raise ValueError("unexpected UMI scheduler startup source")
    text = data.decode()
    points = [("\tload_context(thread);", "boot_thread", "thread", True),
              ("\tsched_startup();", "scheduled", "", False),
              ("\t(void) spllo();", "after_spllo", "", False)]
    begin = text.index("\nkernel_bootstrap(void)\n{")
    end = text.index("\n\ttrust_cache_runtime_init();", begin)
    region = text[begin:end]
    for anchor, name, arg, before in points:
        if region.count(anchor) != 1:
            raise ValueError("ambiguous scheduler probe location")
        label = ("umi26_m18_" if m18 else "umi26_m17_" if m17 else "umi26_m16_") + name
        prototype = "thread_t" if arg else "void"
        hook = f"\textern void {label}({prototype});\n\t{label}({arg});"
        region = region.replace(anchor, hook + "\n" + anchor if before else anchor + "\n" + hook)
    return text[:begin] + region + text[end:]


APFS_INIT_SHA256 = "75cd0e74b9f920b9df9c6d977aa06a02394320d906b2b7c38946326bb1ca49d0"
APFS_ALTERNATE_SHA256 = "7d8c473658a55661e69e28002541a9c90c5ca2fbf5ceed1cc58f184fb805390f"
APFS_FIXTURE_SHA256 = "0070954808ebe5cee36197ee4511c3e73edb7a1467c2c78e6eeab6f38c375151"


def stage_apfs_fixture(path, inc, root_probe=False):
    """Only exact, reproducible test disks. Never embed arbitrary files."""
    if not path.is_file():
        raise ValueError("expected a regular synthetic APFS image")
    if root_probe:
        layout = inc / "umi26_apfs_layout.h"
        if path.stat().st_size == 4522 * 4096:
            if __package__:
                from .pack_apfs_tree import pack_tree
            else:
                from pack_apfs_tree import pack_tree
            with path.open("rb") as src:
                packed = pack_tree(src.read(4522 * 4096 + 1))
            layout.write_text(f"#define UMI26_LARGE_TREE 1\n#define UMI26_PACKED_BYTES {len(packed)}u\n",
                              encoding="ascii")
            with (inc / "umi26_apfs_fixture.h").open("x", encoding="ascii") as f:
                for offset in range(0, len(packed), 32):
                    f.write(",".join(map(str, packed[offset:offset + 32])) + ",\n")
            return
    with path.open("rb") as src:
        data = src.read(4194305)
    digest = hashlib.sha256(data).hexdigest()
    init = root_probe and digest == APFS_INIT_SHA256
    if len(data) != 4194304 or (not init and digest not in (APFS_FIXTURE_SHA256, APFS_ALTERNATE_SHA256)):
        raise ValueError("expected the exact APFS test fixture, including its generated UUID")
    if root_probe:
        with layout.open("x", encoding="ascii") as f:
            if init:
                f.write("#define UMI26_INIT_PROBE 1\n#define UMI26_INIT_LENGTH 50096u\n")
    stored = 104 if init else 94
    if any(data[stored * 4096:]):
        raise ValueError("unexpected nonzero data after the last fixture extent")
    with (inc / "umi26_apfs_fixture.h").open("x", encoding="ascii") as f:
        if digest == APFS_ALTERNATE_SHA256:
            f.write("#define UMI26_SECOND_TREE 1\n")
        for offset, byte in enumerate(data[:stored * 4096]):
            if byte:
                f.write(f"[{offset}]={byte},\n")


def build(tree, source, out, virt=False, paired=False, m12=False, m13=False, m14=False, m15=False,
          m16=False, m17=False, m18=False, disk_probe=False, block_probe=False, volume_probe=False,
          apfs_fixture=None, root_probe=False):
    if root_probe and apfs_fixture is None:
        raise ValueError("root probe requires a pinned APFS volume")
    if apfs_fixture is not None and not volume_probe:
        raise ValueError("APFS fixture requires --volume-probe")
    if volume_probe and not (paired and m18 and not disk_probe and not block_probe):
        raise ValueError("volume probe requires its own --paired --m18 build")
    if block_probe and not (paired and m18 and not disk_probe):
        raise ValueError("block probe requires a separate --paired --m18 build")
    if disk_probe and not (paired and m18):
        raise ValueError("disk probe requires --paired --m18")
    if sum((virt, m12, m13, m14, m15, m16, m17, m18)) > 1 or (paired and (virt or m12)):
        raise ValueError("choose one diagnostic exit profile")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory).resolve()
        inc = tmp / "include"
        inc.mkdir()
        if apfs_fixture is not None:
            stage_apfs_fixture(apfs_fixture, inc, root_probe)
        header = "drivers/board/board.h"
        data = (source / header).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != PIN[header]:
            raise ValueError("unexpected board header")
        (inc / "board.h").write_bytes(data)
        (inc / "machine_routines.c").write_text(virtual_timer(
            (tree / "osfmk/arm64/machine_routines.c").read_bytes()))
        compile_component(tmp, inc / "machine_routines.c", tree, inc, "machine_routines", virt=virt)
        compile_component(tmp, ROOT / "kernel/umi26_irq.c", tree, inc, "machine_routines",
                          virt=virt, paired=paired, disk_probe=disk_probe, block_probe=block_probe,
                          volume_probe=volume_probe,
                          m12=m12, m13=m13, m14=m14, m15=m15, m16=m16, m17=m17, m18=m18)
        if block_probe or volume_probe:
            compile_component(tmp, ROOT / "kernel/umi26_block.c", tree, inc, "memdev",
                              paired=True, m18=True, block_probe=block_probe, volume_probe=volume_probe,
                              apfs_fixture=apfs_fixture is not None, root_probe=root_probe)
        for name in ("umi26_early.c", "umi26_platform.c"):
            compile_component(tmp, ROOT / "kernel" / name, tree, inc, "umi26_board",
                              virt=virt, paired=paired, m16=m16 and name == "umi26_early.c",
                              m17=m17 and name == "umi26_early.c",
                              m18=m18 and name == "umi26_early.c")
        (inc / "start.s").write_text(instrument((tree / "osfmk/arm64/start.s").read_bytes()))
        compile_component(tmp, inc / "start.s", tree, inc, "start")
        compile_component(tmp, ROOT / "kernel/umi26_live.c", tree, inc, "umi26_board",
                          m12=m12, m13=m13, m14=m14, m15=m15, m16=m16, m17=m17, m18=m18)
        compile_component(tmp, ROOT / "kernel/umi26_trust.c", tree, inc, "kern_trustcache")
        # Use the same typed-allocation declarations as the original Linux XNU build.
        compat = (tree.parent / "deps/hostinc/xnu_clang_compat.h").read_bytes()
        if hashlib.sha256(compat).hexdigest() != "6d517897a0f0ddf38cac0cc484969d35e8d5479778dc57ed2098141f2c141adb":
            raise ValueError("review the original Linux XNU compiler compatibility header")
        (inc / "xnu_clang_compat.h").write_bytes(compat)
        shutil.copyfile(ROOT / "kernel/umi26_trust_storage.h", inc / "umi26_trust_storage.h")
        (inc / "kern_trustcache.c").write_text(trust_source(
            (tree / "bsd/kern/kern_trustcache.c").read_bytes()))
        compile_component(tmp, inc / "kern_trustcache.c", tree, inc, "kern_trustcache")
        check_trust_code(tmp, tree / "BUILD/obj/RELEASE_ARM64_UMI/bsd/RELEASE/kern_trustcache.o",
                         tmp / "kern_trustcache.o")
        (inc / "kern_mib.c").write_text(mib_source((tree / "bsd/kern/kern_mib.c").read_bytes()))
        compile_component(tmp, inc / "kern_mib.c", tree, inc, "kern_mib")
        if m16 or m17 or m18:
            (inc / "startup.c").write_text(instrument_scheduler(
                (tree / "osfmk/kern/startup.c").read_bytes(), m17=m17, m18=m18))
            compile_component(tmp, inc / "startup.c", tree, inc, "startup", m16=m16, m17=m17, m18=m18)
            (inc / "IOService.cpp").write_text(diskless_service(
                (tree / "iokit/Kernel/IOService.cpp").read_bytes()))
            iig = tree.parent / "rebuilt-1/DriverKit"
            if not (iig / "IOService.h").is_file():
                raise ValueError("missing local rebuilt DriverKit headers")
            (inc / "iig").mkdir()
            shutil.copytree(iig, inc / "iig/DriverKit", ignore=shutil.ignore_patterns("*.cpp"))
            compile_component(tmp, inc / "IOService.cpp", tree, inc, "IOService", m16=m16, m17=m17, m18=m18)
            base = tree.parent / "rebuilt-1/iokit/RELEASE/IOService.cpo"
            for mode in ("-gu", "-gU"):
                def names(obj):
                    return sorted(subprocess.check_output(["llvm-nm", mode, "-j", obj]).splitlines())
                if names(base) != names(tmp / "IOService.o"):
                    raise ValueError("IOService symbol dependencies changed")
        out.mkdir()
        if block_probe or volume_probe:
            shutil.copyfile(tmp / "umi26_block.o", out / "umi26_block.o")
        if m16 or m17 or m18:
            shutil.copyfile(tmp / "startup.o", out / "startup.o")
            shutil.copyfile(tmp / "IOService.o", out / "IOService.o")
        for name in ("umi26_platform.o", "kern_mib.o", "kern_trustcache.o", "umi26_live.o", "start.o",
                     "umi26_irq.o", "machine_routines.o", "umi26_early.o", "umi26_trust.o"):
            shutil.copyfile(tmp / name, out / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tree", "alioth", "output"):
        parser.add_argument(name, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--virt-irq", action="store_true", help="QEMU virt only, never for UMI")
    mode.add_argument("--paired", action="store_true", help="QEMU CPU 0 supervising CPU 7 only")
    mode.add_argument("--m12", action="store_true", help="UMI core 7 exits after stage 4, before GIC setup")
    probe = parser.add_mutually_exclusive_group()
    probe.add_argument("--m18", action="store_true",
                       help="CPU 7 alternating pairs of workers over five minutes, optionally with --paired")
    probe.add_argument("--m17", action="store_true",
                       help="CPU 7 sustained worker wakeups, optionally with --paired")
    probe.add_argument("--m16", action="store_true",
                       help="CPU 7 XNU scheduler and delayed wakeup, optionally with --paired")
    probe.add_argument("--m15", action="store_true",
                       help="five acknowledged CPU 7 timer interrupts, optionally with --paired")
    probe.add_argument("--m14", action="store_true",
                       help="one virtual timer interrupt on CPU 7, optionally with --paired")
    probe.add_argument("--m13", action="store_true",
                        help="read GIC and timer after stage 4, optionally with --paired")
    storage = parser.add_mutually_exclusive_group()
    parser.add_argument("--root-probe", action="store_true", help="isolated BSD root mount with --apfs-fixture")
    parser.add_argument("--apfs-fixture", type=Path,
                        help="use the pinned synthetic probe.apfs with --paired --m18 --volume-probe")
    storage.add_argument("--volume-probe", action="store_true",
                         help="early devfs and VFS dispatch via BSD in a separate --paired --m18 build")
    storage.add_argument("--block-probe", action="store_true",
                         help="BSD block device in a separate --paired --m18 build")
    storage.add_argument("--disk-probe", action="store_true",
                        help="synthetic disk workers, only with --paired --m18")
    args = parser.parse_args()
    if args.volume_probe and not (args.paired and args.m18):
        parser.error("--volume-probe requires --paired --m18")
    if args.block_probe and not (args.paired and args.m18):
        parser.error("--block-probe requires --paired --m18")
    if args.disk_probe and not (args.paired and args.m18):
        parser.error("--disk-probe requires --paired --m18")
    if (args.m13 or args.m14 or args.m15 or args.m16 or args.m17 or args.m18) and (args.virt_irq or args.m12):
        parser.error("--m13 through --m18 can only be combined with --paired")
    build(args.tree.resolve(), args.alioth.resolve(), args.output,
          args.virt_irq, args.paired, args.m12, args.m13, args.m14, args.m15, args.m16, args.m17, args.m18,
          disk_probe=args.disk_probe, block_probe=args.block_probe, volume_probe=args.volume_probe,
          apfs_fixture=args.apfs_fixture, root_probe=args.root_probe)
