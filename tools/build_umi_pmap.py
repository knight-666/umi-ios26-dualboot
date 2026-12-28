"""Compile a separate PPL pmap diagnostic object and an isolated ARM64 fixture.

Accept only a trusted, local RELEASE_ARM64_UMI lab. Never install this provisional
interface object as a platform library or replace the normal build's pmap.o.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from .report_umi_xnu import arm64_kind
else:
    from report_umi_xnu import arm64_kind

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "osfmk/arm/pmap/pmap.c": "90312d444fae75ef692106aa0ce755bfcf046395fe39d0c8bda72077d2adb9f0",
    "osfmk/arm/pmap/pmap_data.h": "54e95609345758ef01e64b7cff7ec88bc63c45ea3eab277035e25b40b76de6b6",
    "osfmk/arm64/caches_asm.s": "1ee90140c81655f6e5eced4049f0887e3f75f6d8e77a491c8a36531e3db6d328",
}
INCLUDES = "#include <arm64/ppl/sart.h>\n#include <arm64/ppl/uat.h>"
FUNCTIONS = ("pmap_valid_page", "pmap_valid_address", "pmap_user_va_bits",
             "pmap_kernel_va_bits", "pmap_shared_region_size_min")


def stage(src, out):
    for name, digest in PINS.items():
        if hashlib.sha256((src / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"unreviewed XNU source: {name}")
    for header in ("sart.h", "uat.h"):
        if (src / "osfmk/arm64/ppl" / header).exists():
            raise ValueError("review the available platform headers before using this experiment")
    source = (src / "osfmk/arm/pmap/pmap.c").read_text()
    if source.count(INCLUDES) != 1 or source.count("sart_bootstrap();") != 1:
        raise ValueError("unexpected header or bootstrap call")
    # Keep all original function bodies intact, including external hardware calls.
    adapter = (ROOT / "kernel/umi26_pmap.inc").read_text()
    out.mkdir()
    (out / "pmap.c").write_text(source.replace(INCLUDES, adapter))


def compile_pmap(lab, build, out, clang):
    path = lab / "release/osfmk/arm/pmap/pmap.c"
    objdir = build / "osfmk/RELEASE"
    meta = json.loads((objdir / "pmap.o.json").read_text().strip().rstrip(","))
    args = meta["arguments"]
    if (Path(meta["file"]) != path or Path(meta["directory"]) != objdir
            or Path(args[0]).resolve() != clang.resolve() or meta["output"] != "pmap.o"
            or "-c" not in args or "CONFIG_PMAP_PPL" not in args
            or not any("ARM64_BOARD_CONFIG_UMI" in s for s in args)):
        raise ValueError("unexpected pmap compiler record")
    args[0] = str(clang)
    args[args.index(str(path))] = str(out / "pmap.c")
    args += ["-I", str(path.parent), "-Werror=implicit-function-declaration",
             "-Werror=incompatible-function-pointer-types", "-Werror=incompatible-pointer-types"]
    slot = args.index("-o") + 1
    args[slot] = str(out / "pmap.o")
    subprocess.run(args, cwd=objdir, check=True)
    args[slot] = str(out / "pmap.bc")
    subprocess.run(args + ["-emit-llvm"], cwd=objdir, check=True)


def check_cache(disassembly):
    # The adapter is valid only for XNU's non-Apple branch with no HID accesses.
    def body(symbol):
        lines = disassembly.split("\n" + symbol + ":\n", 1)
        if len(lines) != 2:
            raise ValueError(f"missing {symbol}")
        return " ".join(lines[1].split("\n_", 1)[0].split())
    branch = body("_CleanPoC_DcacheRegion_Force")
    clean = body("_CleanPoC_DcacheRegion_internal")
    if (not re.fullmatch(r"[0-9a-f]+: (?:[0-9a-f]{2} ){4}b _CleanPoC_DcacheRegion_internal", branch)
            or not re.search(r"dsb sy .*dc cvac, x0 .*dsb sy .*ret$", clean)
            or re.search(r"\b(?:msr|mrs|bl|blr)\b", clean)):
        raise ValueError("unexpected cache clean implementation")


def input_list(previous, build, out, tools):
    entries = [Path(s) for s in previous.read_text().splitlines()]
    obj = out / "pmap.o"
    cache = build / "osfmk/RELEASE/caches_asm.o"
    if (cache not in entries or len(entries) != len(set(entries))
            or any(p.name == "pmap.o" for p in entries)
            or any(arm64_kind(p) != 1 for p in entries + [obj])):
        raise ValueError("need a complete, unique prior object list without pmap.o")
    asm = subprocess.check_output([tools / "llvm-objdump", "--macho", "-d", cache], text=True)
    check_cache(asm)
    nm = subprocess.check_output([tools / "llvm-nm", "-g", obj], text=True)
    required = (" T _pmap_bootstrap", " T _pmap_enter", " T _pmap_remove",
                " U _sart_bootstrap", " U _CleanPoC_DcacheRegion_Force")
    if not all(any(line.endswith(s) for line in nm.splitlines()) for s in required):
        raise ValueError("unexpected pmap symbol dependencies")
    with (out / "input.list").open("x") as f:
        for p in entries + [obj]:
            print(p, file=f)


def probe(out, tools):
    # Only the fixture uses extracted routines. The full link always uses pmap.o.
    subprocess.run([tools / "llvm-extract", *("--func=" + name for name in FUNCTIONS),
                    "--glob=vm_first_phys", "--glob=vm_last_phys", "pmap.bc", "-o", "funcs.bc"],
                   cwd=out, check=True)
    compiler = [tools / "clang", "-target", "arm64-apple-ios16.5", "-ffreestanding", "-c"]
    subprocess.run(compiler + ["-O2", "funcs.bc", "-o", "funcs.o"], cwd=out, check=True)
    subprocess.run(compiler + ["-O1", ROOT / "tests/xnu26/pmap_fixture.c", "-o", "fixture.o"],
                   cwd=out, check=True)
    subprocess.run([tools / "ld64.lld", "-arch", "arm64", "-platform_version", "ios", "16.5", "16.5",
                    "-e", "_umi26_run", "-dead_strip", "-no_fixup_chains", "-o", "pmap-test.macho",
                    "fixture.o", "funcs.o"], cwd=out, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path, help="updated.list from rebuild_driverkit.py")
    parser.add_argument("output", type=Path, help="new diagnostic folder inside the lab")
    args = parser.parse_args()
    lab = Path.cwd()
    dest = args.output.resolve()
    if dest.parent != lab:
        parser.error("choose a new directory directly inside the lab")
    tools = lab / "llvm20/usr/lib/llvm-20/bin"
    os.environ["LD_LIBRARY_PATH"] = str(lab / "llvm20/usr/lib/x86_64-linux-gnu")
    build = lab / "release/BUILD/obj/RELEASE_ARM64_UMI"
    stage(lab / "release", dest)
    compile_pmap(lab, build, dest, tools / "clang")
    input_list(args.previous, build, dest, tools)
    probe(dest, tools)
    print("Experimental pmap.o and standalone pmap-test.macho only. No boot image.")
