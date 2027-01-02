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
       ("loadModule", "load", "query", "getCapabilities", "queryGetTCType", "queryGetCapabilities",
        "queryGetHashType", "queryGetFlags", "queryGetConstraintCategory")},
    "queryGetUUID offset": "UMI_QUERY_UUID",
    **{name + " offset": "O(TrustCacheInterface_t, " + name + ")" for name in
       ("constructInvalid", "extractModule", "getModule", "getUUID", "checkRuntimeForUUID")},
}
REPORT = struct.Struct("<" + "I" * len(FIELDS))


def read_report(raw):
    if len(raw) != REPORT.size:
        raise ValueError("unexpected ARM64 layout report length")
    fields = dict(zip(FIELDS, REPORT.unpack(raw)))
    if fields["queryGetUUID offset"] == 0xffffffff:
        if fields["TrustCache version"] != 3:
            raise ValueError("missing UUID query in unexpected interface")
        fields["queryGetUUID offset"] = None
    return fields


def measure(tree, compare=None, target=None, *, amfi_only=False):
    if amfi_only and compare is None:
        raise ValueError("AMFI-only comparison needs a reference include root")
    overlay = HEADERS[:1] if amfi_only else HEADERS
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory).resolve()
        inc = tmp / "include"
        inc.mkdir()
        if compare is not None:
            # Only overlay the two local declarations, not a second kernel's
            # configuration, build commands or implementation files.
            for name in overlay:
                dest = inc / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((compare / name).read_bytes())
        src = inc / "umi_layout.c"
        src.write_text("""
#include <libkern/libkern.h>
#include <libkern/img4/interface.h>
#include <libkern/amfi/amfi.h>
#define O(t, f) __builtin_offsetof(t, f)
#if TRUST_CACHE_INTERFACE_VERSION == 4
#define UMI_QUERY_UUID O(TrustCacheInterface_t, queryGetUUID)
#elif TRUST_CACHE_INTERFACE_VERSION == 3
#define UMI_QUERY_UUID 0xffffffffu
#else
#error "unreviewed TrustCache interface"
#endif
__attribute__((used,section("__DATA,__umi_layout")))
const unsigned int layout[] = {
""" + ",\n".join(FIELDS.values()) + "\n};\n")
        compile_component(tmp, src, tree, inc, "kern_trustcache")
        deps = (tmp / "umi_layout.d").read_text().split()
        for name in HEADERS:
            expected = inc if compare is not None and name in overlay else tree / "BUILD/obj/EXPORT_HDRS/libkern"
            if str(expected / name) not in deps:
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
            actual = "absent" if candidate[field] is None else candidate[field]
            print(f"{field}: UMI {target[field]}, comparison {actual}")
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
    parser.add_argument("--amfi-only", action="store_true",
                        help="compare AMFI with target Image4 headers in both measurements")
    args = parser.parse_args()
    if args.amfi_only and not args.compare:
        parser.error("--amfi-only requires --compare")
    if args.amfi_only:
        print("Inspecting AMFI only. Image4 is from the target in both builds.")
    target = measure(args.tree.resolve())
    if args.compare is None:
        for name, value in target.items():
            print(f"{name}: {value}")
        return 0
    return report(target, measure(args.tree.resolve(), args.compare.resolve(), target, amfi_only=args.amfi_only))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        # Clang already printed its diagnostic. Do not dump its argument
        # list (including the local project paths and all kernel macros).
        if isinstance(exc, subprocess.CalledProcessError):
            raise SystemExit("Layout check failed. No compatibility result.") from None
        raise SystemExit(str(exc)) from None
