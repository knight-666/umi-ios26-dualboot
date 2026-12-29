"""Compare local XNU interface headers with the UMI ARM64 consumer, without linking."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

if __package__:
    from .build_xnu_probe import compile_component, ROOT
else:
    from build_xnu_probe import compile_component, ROOT

HEADERS = ("libkern/amfi/amfi.h", "libkern/img4/interface.h")
# Keep the field names and corresponding C expressions together. The probe
# emits only integers. Its object never enters the platform link.
FIELDS = {
    "Image4 version": "IMG4_INTERFACE_VERSION",
    "AMFI version": "KERN_AMFI_INTERFACE_VERSION",
    "TrustCache version": "TRUST_CACHE_INTERFACE_VERSION",
    "Image4 bytes": "sizeof(img4_interface_t)",
    "runtime_default offset": "O(img4_interface_t, i4if_v7.runtime_default)",
    "AMFI bytes": "sizeof(amfi_t)",
    "TrustCache offset": "O(amfi_t, TrustCache)",
    "TrustCache bytes": "sizeof(TrustCacheInterface_t)",
    **{name + " offset": "O(TrustCacheInterface_t, " + name + ")" for name in
       ("loadModule", "load", "query", "getCapabilities", "constructInvalid", "checkRuntimeForUUID")},
}
REPORT = struct.Struct("<" + "I" * len(FIELDS))


def read_report(raw):
    if len(raw) != REPORT.size:
        raise ValueError("unexpected ARM64 layout report length")
    return dict(zip(FIELDS, REPORT.unpack(raw)))


def measure(tree, compare=None, target=None):
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory).resolve()
        inc = tmp / "include"
        inc.mkdir()
        if compare is not None:
            # Only overlay the two local declarations, not a second kernel's
            # configuration, build commands or implementation files.
            for name in HEADERS:
                dest = inc / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((compare / name).read_bytes())
        src = inc / "umi_layout.c"
        src.write_text("""
#include <libkern/libkern.h>
#include <libkern/img4/interface.h>
#include <libkern/amfi/amfi.h>
#define O(t, f) __builtin_offsetof(t, f)
__attribute__((used,section("__DATA,__umi_layout")))
const unsigned int layout[] = {
""" + ",\n".join(FIELDS.values()) + "\n};\n")
        compile_component(tmp, src, tree, inc, "kern_trustcache")
        deps = (tmp / "umi_layout.d").read_text().split()
        expected = inc if compare is not None else tree / "BUILD/obj/EXPORT_HDRS/libkern"
        if any(str(expected / name) not in deps for name in HEADERS):
            raise ValueError("wrong interface header selected")
        subprocess.run(["llvm-objcopy", "--dump-section", "__DATA,__umi_layout=layout.bin",
                        "umi_layout.o", "unused.o"], cwd=tmp, check=True)
        result = read_report((tmp / "layout.bin").read_bytes())
        if compare is None or result == target:
            # Also check the signatures when the layout appears compatible.
            compile_component(tmp, ROOT / "kernel/umi26_trust.c", tree, inc, "kern_trustcache")
        return result


def report(target, candidate):
    different = False
    for field in FIELDS:
        if target[field] != candidate[field]:
            print(f"{field}: UMI {target[field]}, comparison {candidate[field]}")
            different = True
    if different:
        print("INCOMPATIBLE: measured interface versions or layouts differ.")
        return 3
    print("Measured fields match only. Provider functionality and signature validation untested.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="configured UMI XNU tree")
    parser.add_argument("--compare", type=Path, help="trusted local XNU libkern include root")
    args = parser.parse_args()
    target = measure(args.tree.resolve())
    if args.compare is None:
        for name, value in target.items():
            print(f"{name}: {value}")
        return 0
    return report(target, measure(args.tree.resolve(), args.compare.resolve(), target))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        # Clang already printed its diagnostic. Do not dump its argument
        # list (including the local project paths and all kernel macros).
        if isinstance(exc, subprocess.CalledProcessError):
            raise SystemExit("Layout check failed. No compatibility result.") from None
        raise SystemExit(str(exc)) from None
