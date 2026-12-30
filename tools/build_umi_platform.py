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


def build(tree, source, out, virt=False, paired=False, m12=False, m13=False, m14=False, m15=False):
    if sum((virt, m12, m13, m14, m15)) > 1 or (paired and (virt or m12)):
        raise ValueError("choose one diagnostic exit profile")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory).resolve()
        inc = tmp / "include"
        inc.mkdir()
        header = "drivers/board/board.h"
        data = (source / header).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != PIN[header]:
            raise ValueError("unexpected board header")
        (inc / "board.h").write_bytes(data)
        (inc / "machine_routines.c").write_text(virtual_timer(
            (tree / "osfmk/arm64/machine_routines.c").read_bytes()))
        compile_component(tmp, inc / "machine_routines.c", tree, inc, "machine_routines", virt=virt)
        compile_component(tmp, ROOT / "kernel/umi26_irq.c", tree, inc, "machine_routines",
                          virt=virt, paired=paired, m12=m12, m13=m13, m14=m14, m15=m15)
        for name in ("umi26_early.c", "umi26_platform.c"):
            compile_component(tmp, ROOT / "kernel" / name, tree, inc, "umi26_board",
                              virt=virt, paired=paired)
        (inc / "start.s").write_text(instrument((tree / "osfmk/arm64/start.s").read_bytes()))
        compile_component(tmp, inc / "start.s", tree, inc, "start")
        compile_component(tmp, ROOT / "kernel/umi26_live.c", tree, inc, "umi26_board",
                          m12=m12, m13=m13, m14=m14, m15=m15)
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
        out.mkdir()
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
    probe.add_argument("--m15", action="store_true",
                       help="five acknowledged CPU 7 timer interrupts, optionally with --paired")
    probe.add_argument("--m14", action="store_true",
                       help="one virtual timer interrupt on CPU 7, optionally with --paired")
    probe.add_argument("--m13", action="store_true",
                        help="read GIC and timer after stage 4, optionally with --paired")
    args = parser.parse_args()
    if (args.m13 or args.m14 or args.m15) and (args.virt_irq or args.m12):
        parser.error("--m13, --m14 and --m15 can only be combined with --paired")
    build(args.tree.resolve(), args.alioth.resolve(), args.output,
          args.virt_irq, args.paired, args.m12, args.m13, args.m14, args.m15)
