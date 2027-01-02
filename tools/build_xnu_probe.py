"""Cross-compile a local ARM64 component test against Apple's XNU 12377.121.6."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

if __package__:
    from .build_loader import ROOT, between
    from .check_board import prepare
else:
    from build_loader import ROOT, between
    from check_board import prepare

INPUTS = {
    "pexpert/gen/device_tree.c": "8dccf6192ddaf4c77e504912a44883447a2eae23e3c7f149e0b0997042903614",
    "pexpert/gen/bootargs.c": "d1e3aba9f4e36ae257b1c034be43aa7b0f5d132be9b10ea615c59b25fde47abf",
    "pexpert/arm/pe_bootargs.c": "2631e83be9a7b655ecc7bcaffc2912bc0388eb30925fedee98991546a8bb92d7",
    "pexpert/pexpert/device_tree.h": "4778156e16addc5cd631be849e6cb72c2eed7c6de6346e3638e5e5756a31e37c",
    "pexpert/pexpert/arm64/boot.h": "479a74f100116358a0e425d8deefc62c5bcbee72e49e69721c9e2d9c53465cd3",
}
TESTS = ROOT / "tests/xnu26"
OUT = ROOT / "out/xnu26-probe"


def setup(xnu, tmp):
    # Build from LF-normalized copies. Never edit the XNU checkout.
    for name, digest in INPUTS.items():
        data = (xnu / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"expected xnu-12377.121.6: {name}")
        path = tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    # Use the actual XNU device-tree and ARM64 boot headers. Other kernel
    # dependencies are represented by the freestanding test declarations.
    includes = tmp / "test-include"
    for name in ("pexpert/protos.h", "pexpert/pexpert.h", "mach/mach_types.h",
                 "mach/machine/vm_types.h", "mach/vm_types.h", "kern/debug.h",
                 "kern/kern_types.h", "kern/kalloc.h", "libkern/kernel_mach_header.h",
                 "os/overflow.h", "sys/types.h", "sys/appleapiopts.h", "libkern/libkern.h",
                 "pexpert/arm/consistent_debug.h", "pexpert/arm/protos.h"):
        path = includes / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (includes / "pexpert/boot.h").write_text("#include <pexpert/arm64/boot.h>\n")
    u = (tmp / "loader.c").read_text(encoding="utf-8")
    props = "".join(between(u, f"static void\ndt_prop_u{bits}(", "\n}") + "\n}\n"
                    for bits in (32, 64))
    (tmp / "dt_int.inc").write_text(props)
    (tmp / "supervisor.inc").write_text(
        between(u, "if (umi_menu_run_deadline != 0 && kernel_mpidr == this_mpidr)", "#endif"))
    (tmp / "allowed_args.inc").write_text(
        between((ROOT / "loader/umi26.h").read_text(), "static int\numi26_args_ok(",
                "static int\numi26_cmdline_fits("))
    (tmp / "cores.inc").write_text(between(u, "uint64_t cpu_mpidr[8] =", 'dt_begin(&w, "cpus");'))
    (tmp / "cpu_nodes.inc").write_text(between(u, 'dt_begin(&w, "cpus");', "/* UMI's external modem"))
    (tmp / "gic.inc").write_text(between(u, 'dt_begin(&w, "gic");', "if (plat->uart != 0)"))
    (tmp / "publish_tree.inc").write_text(
        between(u, "ba->deviceTreeP = dt_pa - slide;", "if (!umi26_layout_ok("))
    fill = between(u, "memset(ba, 0, PAGE_SIZE_MAX);", "/* any display")
    fill += between(u, "ba->video.v_baseAddr = SCREEN.base;", "ba->video.v_depth = 32;")
    (tmp / "fill.inc").write_text(
        "#define PAGE_SIZE_MAX 16384\n#define UMI26_LOG_BYTES 0x100000ULL\n" +
        between(u, "#define KERNEL_VIRT_BASE", "\n") + "\nint verbose = 0;\n" +
        fill + "ba->video.v_depth = 32;\n")


def compile_board(tmp, src, tree, common=False):
    """Use the UMI kernel's generated header tree, without replaying build commands."""
    board_dir = tree / "pexpert/arm"
    if common:
        # Supply both headers from this run's pinned common generator.
        # Keep the original darwin tree and its generated board files intact.
        board_dir = tmp / "common-include"
        board_dir.mkdir(exist_ok=True)
    for name, generated in (("board.h", "drivers/board/board.h"), ("board_table.h", "board_table.h")):
        if common:
            shutil.copyfile(tmp / generated, board_dir / name)
        elif (board_dir / name).read_bytes() != (tmp / generated).read_bytes():
            raise ValueError(f"stale UMI board input: {name}")
    compile_component(tmp, src, tree, board_dir, src.stem)


def compile_component(tmp, src, tree, board_dir, template, *, virt=False, paired=False, disk_probe=False, block_probe=False,
                      volume_probe=False, apfs_fixture=False, root_probe=False, m12=False, m13=False, m14=False, m15=False, m16=False, m17=False, m18=False):
    """Compile a board component using only the selected UMI object's macros."""
    if root_probe and not apfs_fixture:
        raise ValueError("root probe requires an APFS fixture")
    if apfs_fixture and not (volume_probe and src.name == "umi26_block.c"):
        raise ValueError("APFS fixture requires the paired volume driver")
    if volume_probe and block_probe:
        raise ValueError("choose one block probe or volume probe")
    block_driver = block_probe or volume_probe
    if block_driver and not (paired and m18 and not disk_probe and
                            (src.name, template) in (("umi26_irq.c", "machine_routines"),
                                                     ("umi26_block.c", "memdev"))):
        raise ValueError("block probe requires the paired M18 scheduler and BSD driver")
    if not block_driver and (src.name == "umi26_block.c" or template == "memdev"):
        raise ValueError("BSD disk unit requires block probe")
    if disk_probe and not (paired and m18 and src.name == "umi26_irq.c"):
        raise ValueError("disk probe is only for the paired M18 scheduler")
    if m12 and (virt or paired or src.name not in ("umi26_irq.c", "umi26_live.c")):
        raise ValueError("M12 applies only to the UMI stage-four exit and progress reader")
    if m13 and (virt or m12 or src.name not in ("umi26_irq.c", "umi26_live.c")):
        raise ValueError("M13 requires its own stage-four sampler and progress reader")
    if m14 and (virt or m12 or m13 or src.name not in ("umi26_irq.c", "umi26_live.c")):
        raise ValueError("M14 needs an isolated one-shot timer profile")
    if m15 and (virt or m12 or m13 or m14 or src.name not in ("umi26_irq.c", "umi26_live.c")):
        raise ValueError("M15 needs an isolated repeated timer profile")
    if (m16 or m17 or m18) and (virt or m12 or m13 or m14 or m15 or sum((m16, m17, m18)) > 1 or
                src.name not in ("umi26_irq.c", "umi26_live.c", "umi26_early.c", "startup.c", "IOService.cpp",
                                 "umi26_block.c")):
        raise ValueError("select one scheduler diagnostic profile")
    obj = tree / "BUILD/obj"
    bsd = template in ("bsd_init", "kern_mib", "kern_trustcache", "memdev")
    assembly = template == "start"
    subsystem = "osfmk" if template in ("start", "machine_routines", "startup") else ("bsd" if bsd else "pexpert")
    # Static compatibility check only. Use the target libkern C++ configuration.
    libcpp = template == "OSDictionary"
    if libcpp:
        if src.name != "parser.cpp" or src.parent != tmp or any(
                (virt, paired, m12, m13, m14, m15, m16, m17, m18, block_driver, disk_probe)):
            raise ValueError("expected isolated libkern parser check")
        subsystem = "libkern"
    iokit = template == "IOService"
    if iokit:
        if not (m16 or m17 or m18) or src.name != "IOService.cpp":
            raise ValueError("IOService rebuild is only for diskless scheduler trials")
        subsystem = "iokit"
    config = obj / "RELEASE_ARM64_UMI" / subsystem / "RELEASE"
    metadata = template + (".cpo.json" if (iokit or libcpp) else ".o.json")
    record = json.loads((config / metadata).read_text().strip().rstrip(","))
    args = record["arguments"]
    macros = []
    for i, arg in enumerate(args):
        if arg in ("-D", "-U"):
            if i+1 >= len(args) or not re.fullmatch(r"[A-Za-z_]\w*(?:=[\w ()*/]+)?", args[i+1]):
                raise ValueError("unexpected kernel macro argument")
            macros.append(arg + args[i+1])
    if "-DARM64_BOARD_CONFIG_UMI" not in macros or "-DKERNEL" not in macros:
        raise ValueError("expected UMI kernel compilation metadata")
    env = {k: v for k, v in os.environ.items() if k not in
           ("SDKROOT", "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH")}
    resource = Path(subprocess.check_output(["clang", "-print-resource-dir"], env=env,
                                            text=True).strip()).resolve()
    includes = [board_dir, config, tree / subsystem]
    parts = ["pexpert", "osfmk", "bsd", "libkern", "iokit", "libsa", "security", "san"]
    if libcpp:
        parts[:5] = ["libkern", "osfmk", "bsd", "iokit", "pexpert"]
    if bsd:
        parts[:5] = ["bsd", "osfmk", "libkern", "iokit", "pexpert"]
    if iokit:
        parts[:5] = ["iokit", "osfmk", "bsd", "libkern", "pexpert"]
        includes.extend([tree / "iokit/Kernel", board_dir / "iig"])
    includes += [obj / "EXPORT_HDRS" / part for part in parts]
    includes += [tree / "EXTERNAL_HEADERS"]
    if template in ("machine_routines", "startup"):
        includes.append(tree / "osfmk/libsa")
    deps = tmp / (src.stem + ".d")
    # Upstream Clang does not recognize Apple's -Wxnu-typed-allocators pragma.
    warnings = ["-Wno-error=unknown-warning-option"] if bsd or subsystem == "osfmk" else []
    if virt:
        macros.append("-DUMI26_QEMU_VIRT=1")
    if paired:
        macros.append("-DUMI26_QEMU_PAIRED=1")
    if m12:
        macros.append("-DUMI26_M12=1")
    if m13:
        macros.append("-DUMI26_M13=1")
    if m14:
        macros.append("-DUMI26_M14=1")
    if m15:
        macros.append("-DUMI26_M15=1")
    if m16:
        macros.append("-DUMI26_M16=1")
    if block_driver:
        macros.append("-DUMI26_BLOCK_PROBE=1")
    if apfs_fixture:
        macros.append("-DUMI26_APFS_FIXTURE=1")
    if root_probe:
        macros.append("-DUMI26_ROOT_PROBE=1")
    if volume_probe:
        macros.append("-DUMI26_VOLUME_PROBE=1")
    if disk_probe:
        macros.append("-DUMI26_DISK_PROBE=1")
    if m18:
        macros.append("-DUMI26_M18=1")
    if m17:
        macros.append("-DUMI26_M17=1")
    if template == "kern_mib":
        # Existing perflevel sysctl argument cast in the pinned XNU source.
        warnings.append("-Wno-error=void-pointer-to-int-cast")
    language = ["-x", "assembler-with-cpp"] if assembly else ["-std=gnu11"]
    codegen = ["-mgeneral-regs-only"]
    if (template == "kern_trustcache" and src.name == "kern_trustcache.c") or template == "startup" or iokit or libcpp:
        # This is an existing BSD unit, not early boot assembly. Preserve
        # the original allocation and automatic variable initialization flags.
        codegen = ["-fno-common", "-ftrivial-auto-var-init=zero", "-fno-strict-aliasing",
                   "-fmerge-all-constants", "-fsigned-bitfields", "-momit-leaf-frame-pointer"]
        if iokit or libcpp:
            language = ["-std=gnu++2b", "-fno-use-cxa-atexit", "-fsized-deallocation",
                        "-fapple-kext", "-fc++-static-destructors=none"]
            warnings = ["-Wno-unknown-warning-option", "-Wno-c99-designator",
                        "-Wno-reorder-init-list", "-Wno-deprecated-anon-enum-enum-conversion"]
        language.extend(["-include", board_dir / "xnu_clang_compat.h"])
    subprocess.run(["clang", "--target=arm64-apple-ios26.0", *language, "-O2", "-mkernel",
                    "-march=armv8.2-a", "-ffreestanding", "-nostdinc", "-fno-builtin",
                    *codegen, "-Werror", *warnings, "-include", config / "meta_features.h",
                    *macros, *("-I" + str(d) for d in includes), "-isystem", resource / "include",
                    "-MD", "-MF", deps, "-c", src, "-o", src.stem + ".o"],
                   cwd=tmp, env=env, check=True)
    # Reject unexpected resolved includes, even if an export is a symlink.
    allowed = (ROOT / "kernel", resource / "include", *includes)
    files = [Path(s).resolve() for s in deps.read_text().split()[1:] if s != "\\"]
    if (src not in files or (subsystem == "pexpert" and board_dir / "board.h" not in files) or
            (src.stem == "umi26_board" and board_dir / "board_table.h" not in files) or
            any(not any(f.is_relative_to(d) for d in allowed)
                                or ".sdk/" in str(f).lower() for f in files)):
        raise ValueError("unexpected dependency in UMI board build")
    print(f"{src.name}: checked {len(files)} kernel compilation inputs")


def build(tmp, tree=None, common=False):
    def run(*cmd):
        subprocess.run(cmd, cwd=tmp, check=True)

    objects = []
    sources = [f for f in INPUTS if f.endswith(".c")]
    sources += [ROOT / "kernel/umi26_early.c", ROOT / "kernel/umi26_board.c",
                TESTS / "fixture.c", TESTS / "support.c",
                TESTS / "entry.c"]
    for src in sources:
        obj = Path(src).stem + ".o"
        if tree and src in (ROOT / "kernel/umi26_early.c", ROOT / "kernel/umi26_board.c"):
            compile_board(tmp, src, tree, common)
            objects.append(obj)
            continue
        run("clang", "--target=arm64-apple-ios26.0", "-std=gnu11", "-O2", "-ffreestanding",
            "-fno-builtin", "-fno-stack-protector", "-mgeneral-regs-only",
            "-Werror", "-I.", "-Itest-include", "-Ipexpert", "-Idrivers/board",
            "-I", ROOT / "kernel", "-include", TESTS / "standalone.h", "-c", src, "-o", obj)
        objects.append(obj)
    run("ld64.lld", "-arch", "arm64", "-platform_version", "ios", "26.0", "26.0",
        "-e", "_umi26_run", "-dead_strip", "-no_fixup_chains", "-o", "umi26-test.macho", *objects)
    base = OUT / "common" if common else OUT
    dest = base / "kernel-headers" if tree else base
    dest.mkdir(exist_ok=True, parents=True)
    for name in objects + ["umi26-test.macho"]:
        shutil.copyfile(tmp / name, dest / name)
    print(f"Built ARM64 component test only: {dest / 'umi26-test.macho'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("umi", "xnu"):
        parser.add_argument("--" + arg, type=Path, required=True)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--darwin", type=Path)
    sources.add_argument("--common", type=Path)
    parser.add_argument("--kernel-headers", type=Path, help="existing UMI XNU tree with BUILD/obj")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="umi26-xnu-") as work:
            tmp = Path(work).resolve()
            common = prepare(args.umi, args.darwin or args.common, tmp)
            if common != bool(args.common):
                raise ValueError("board source does not match selected branch")
            setup(args.xnu, tmp)
            build(tmp, args.kernel_headers.resolve() if args.kernel_headers else None, common)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
