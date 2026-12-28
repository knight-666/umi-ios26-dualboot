"""Stage a separate UMI-only XNU 12377.121.6 source tree for Linux builds."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile

if __package__:
    from .check_board import ROOT, prepare
else:
    from check_board import ROOT, prepare


# The unmodified layouts for the explicit byte copies below must not drift.
DATA_FILES = {
    "iokit/Kernel/IOPMrootDomain.cpp": "f4db151b8a4c67a79e845d9df02018e62f608486ab4dfbe52eb18d8fe1c8c7a0",
    "iokit/Kernel/IOPolledInterface.cpp": "2d649976a21d02ab829a7bdf5b43c03283e05a02b7ab22e8bce5b9052a19ce85",
    "iokit/IOKit/IOHibernatePrivate.h": "122f31f5898db53ad6f2f7732dd461305ea801808bb12f7e5f482ded956207f6",
    "iokit/IOKit/pwr_mgt/IOPM.h": "93d7cf740698bb058ae5cb9cf80d55c05c50c0183f413a8250644d7411500f27",
    "iokit/IOKit/pwr_mgt/IOPMPrivate.h": "6d636dcc552959b1a9a7c8817232df33283b2ba62ca371d260b4f52b783b6a04",
    "libkern/c++/OSKext.cpp": "9de4165fa6399f653e0bc5c1eeb0ac37af0e02f9f36655e96a749ec632547d2c",
}


# Compile-time declarations ONLY. No policy providers, patches or libraries.
# TrustCache files match Apple's xnu-8796.121.2 byte-for-byte. The other
# inputs supply opaque pointer declarations and documented property keys.
INTERFACES = {
    "TrustCache/API.h": "a8e2994a5b6ec61e3aaab6516d82041f629322a76bb4ee1339a172aaea14417a",
    "TrustCache/RawTypes.h": "03e945ba48a3b3400012d42fc1b97fb70bc59835985c2921e8173369e40301bf",
    "TrustCache/Return.h": "d15cae97bb0c7cfa690b6ffa71805c7aa0c774e7c0bd23095d6684f564674b44",
    "TrustCache/Types.h": "68f179189fb0f5e37f6898c8a0daa80e44b4a05c5a7834e4ae68e05f1ef99c4a",
    "TrustCache/TypesConfig.h": "bb46daeff6efe7a7bc701741cbc73690b3ee5036aeac7096cbf269b751f0d1d3",
    "CoreEntitlements/V2/API.h": "a71d0bae52845152d01c7662eadd5fa397aa6ac8bb93dd675144fd6acc482e97",
    "CoreEntitlements/V2/Kernel.h": "a31605716b74a287190083fcbbf68ac1c4e5c5ff44aefb75d858047aeb694e16",
    "CodeSignature/Entitlements.h": "736811a79488340c641d3322ea49753444b5d0a3b82179733970b759d3550911",
}


def add_interfaces(src, folder):
    verified = {}
    for name, expected in INTERFACES.items():
        data = (folder / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"unexpected external header: {name}")
        dest = src / "EXTERNAL_HEADERS" / name
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        verified[dest] = data
    for dest, data in verified.items():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(data)


def edit(path, before, after, count=1):
    text = path.read_text()
    if text.count(before) != count:
        raise ValueError(f"unexpected source revision in {path}: {before!r}")
    path.write_text(text.replace(before, after))


def platform_sources(src):
    """Try the public OSFMK files normally supplied in the platform archive."""
    f = src / "osfmk/conf/files.arm64"
    if hashlib.sha256(f.read_bytes()).hexdigest() != "50baa4125c35578069773388c95aafbce60479a2c1ebf44b82c64db034fa51ad":
        raise ValueError("unexpected arm64 file selection")
    # Keep the original PPL versus SPTM conditions in force.
    edit(f, "optional nos_arm_asm config_", "optional config_", 11)
    edit(f, "optional nos_arm_asm", "standard", 12)
    edit(f, "optional nos_arm_pmap", "optional config_pmap_ppl", 6)
    # Snapdragon has no Apple core-type fields or Apple per-SoC tuning
    # registers. Keep the ARM architectural setup and cache maintenance.
    include = "#include <pexpert/arm64/apple_arm64_cpu.h>"
    edit(src / "osfmk/arm64/pcb.c", include, "#ifndef ARM64_BOARD_CONFIG_UMI\n" + include + "\n#endif")
    start = src / "osfmk/arm64/start.s"
    include = "#include <arm64/tunables/tunables.s>"
    edit(start, include, "#ifndef ARM64_BOARD_CONFIG_UMI\n" + include + "\n#endif")
    anchor = "\t// Read MIDR before start of per-SoC tunables"
    edit(start, anchor, "#ifndef ARM64_BOARD_CONFIG_UMI\n" + anchor)
    call = "\tAPPLY_TUNABLES x12, x13, x14"
    edit(start, call, call + "\n#endif")


def configure(src):
    for name, expected in DATA_FILES.items():
        if hashlib.sha256((src / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"unreviewed layout or call site in {name}")
    edit(src / "SETUP/config/doconf", "#!/bin/csh -f", "#!/usr/bin/env -S tcsh -f")
    inc = (ROOT / "kernel/umi_board.inc").read_text()
    anchor = "#ifdef ARM64_BOARD_CONFIG_T6000"
    edit(src / "pexpert/pexpert/arm64/board_config.h", anchor, inc + "\n" + anchor)
    edit(src / "osfmk/arm64/proc_reg.h", "#elif defined (VMAPPLE)",
         "#elif defined (ARM64_BOARD_CONFIG_UMI)\n#define MMU_I_CLINE 6\n"
         "#define MMU_CLINE 6\n#elif defined (VMAPPLE)")
    # doconf prefers MASTER.arm64.umi for -soc umi. No Apple CPMU/pervasive counters.
    master = src / "config/MASTER.arm64.umi"
    if master.exists():
        raise FileExistsError(master)
    shutil.copyfile(src / "config/MASTER.arm64", master)
    edit(master, "#if SOC_IS_VIRTUALIZED", "#if SOC_IS_VIRTUALIZED || defined(SOC_CONFIG_umi)")
    for name in ("osfmk/arm64/sleh.c", "osfmk/arm/machine_routines_common.c"):
        include = "#include <pexpert/arm64/apple_arm64_cpu.h>"
        edit(src / name, include, "#ifndef ARM64_BOARD_CONFIG_UMI\n" + include + "\n#endif")

    # Clang's type traits can still prove a scalar/array is integral.
    check = "static_assert(KALLOC_TYPE_IS_DATA_ONLY(T) || (acquisition == kValueNoCopy),"
    edit(src / "libkern/libkern/c++/OSData.h", check,
         "static_assert(KALLOC_TYPE_IS_DATA_ONLY(T) ||\n"
         "                    (XNU_NO_TYPE_BUILTINS && __is_integral(__remove_all_extents(T))) ||\n"
         "                    (acquisition == kValueNoCopy),")
    # Use the underlying OSData operations only for reviewed plain records.
    for name, value, count in (
        ("libkern/c++/OSKext.cpp", "*header", 2),
        ("iokit/Kernel/IOPMrootDomain.cpp", "*calendar", 1),
        ("iokit/Kernel/IOPMrootDomain.cpp", "gPMStats", 1),
    ):
        edit(src / name, f"OSData::withValue({value})",
             f"OSData::withBytes(&({value}), sizeof({value}))", count)
    for name, value in (("IOPolledInterface", "extent"), ("IOPMrootDomain", "newRecord")):
        edit(src / f"iokit/Kernel/{name}.cpp", f"appendValue({value})",
             f"appendBytes(&{value}, sizeof({value}))")

    arm = src / "pexpert/arm"
    for name in ("umi26_early.c", "umi26_early.h", "umi26_board.c", "umi26_layout.h", "umi26_board_api.h"):
        (arm / name).write_text((ROOT / "kernel" / name).read_text())
    anchor = "pexpert/arm/pe_bootargs.c"
    edit(src / "pexpert/conf/files.arm64", anchor,
         "pexpert/arm/umi26_early.c standard\npexpert/arm/umi26_board.c standard\n" + anchor)
    include = "#include <pexpert/pexpert.h>"
    edit(arm / "pe_init.c", include, include + '\n#include "umi26_early.h"\n'
         'static volatile int umi26_early_result = -1;')
    anchor = "\t\tpe_identify_machine(boot_args_ptr);"
    edit(arm / "pe_init.c", anchor,
         "\t\tumi26_early_result = umi26_check_early(boot_args_ptr);\n" + anchor)


def stage_tree(xnu, umi, darwin, dest, expected_common=False):
    if dest.exists() or dest.is_relative_to(xnu) or any(c.isspace() for c in str(dest)):
        raise ValueError("choose a new directory outside XNU, without spaces")
    with tempfile.TemporaryDirectory(prefix="umi-native-") as work:
        tmp = Path(work)
        if prepare(umi, darwin, tmp) != expected_common:
            raise ValueError("board source does not match selected branch")
        shutil.copytree(xnu, dest, symlinks=True, ignore=shutil.ignore_patterns(".git", "BUILD"))
        for path in dest.rglob("*"):
            if path.is_symlink():
                if not path.resolve().is_relative_to(dest):
                    raise ValueError(f"external symlink in source: {path}")
            elif path.is_file():
                data = path.read_bytes()
                if b"\0" not in data and b"\r\n" in data:
                    path.write_bytes(data.replace(b"\r\n", b"\n"))
        configure(dest)
        for name in ("drivers/board/board.h", "board_table.h"):
            shutil.copyfile(tmp / name, dest / "pexpert/arm" / Path(name).name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("xnu", "umi", "dest"):
        parser.add_argument("--" + name, type=Path, required=True)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--darwin", type=Path)
    sources.add_argument("--common", type=Path)
    parser.add_argument("--interfaces", type=Path, help="optional pinned include/external for compilation tests")
    parser.add_argument("--platform-sources", action="store_true", help="try Apple's additional ARM64 sources")
    args = parser.parse_args()
    stage_tree(args.xnu.resolve(), args.umi.resolve(), (args.darwin or args.common).resolve(),
               args.dest.resolve(), expected_common=bool(args.common))
    if args.interfaces:
        add_interfaces(args.dest.resolve(), args.interfaces.resolve())
    if args.platform_sources:
        platform_sources(args.dest.resolve())
