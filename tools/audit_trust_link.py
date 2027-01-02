"""Read-only UMI trust dependency audit for link_umi_core.py reports.

Accept only trusted, local build outputs. Never link, execute, or modify a
provider. A matching import is evidence of a dependency, not registration.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

if __package__:
    from .trust_arch import select
    from .link_gaps import unresolved
    from .ram_executable import inspect
else:
    from trust_arch import select
    from link_gaps import unresolved
    from ram_executable import inspect


REGISTERS = {"image4": "_img4_interface_register", "amfi": "_amfi_interface_register"}
SLOTS = ("_img4if", "_amfi")
CONTROL = "_register_and_init_prng"
ENTRY = {"__start", "_start_first_cpu"}
PRELINK = {b"__PRELINK_TEXT", b"__PRELINK_INFO", b"__PRELINK_DATA"}
MAX_BYTES = 64 << 20


def require(ok, message):
    if not ok:
        raise ValueError(message)


def header(path, types):
    require(not path.is_symlink() and path.is_file() and 32 <= path.stat().st_size <= MAX_BYTES,
            "expected a local thin Mach-O file of at most 64 MiB")
    with path.open("rb") as f:
        data = f.read(32)
    magic, cpu, subtype, kind, n, length, _, _ = struct.unpack("<8I", data)
    require((magic, cpu, subtype) == (0xfeedfacf, 0x100000c, 0) and kind in types,
            "expected a matching ARM64 ALL Mach-O type (arm64e is not interchangeable)")
    require(0 < 8*n <= length <= path.stat().st_size - 32, "invalid load command area")
    return kind


def empty_prelinks(data):
    """Called after ram_executable.inspect verifies load command and segment bounds."""
    count, = struct.unpack_from("<I", data, 16)
    at, seen = 32, set()
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", data, at)
        if cmd == 0x19:
            raw, _, span, _, size, _, _, n = struct.unpack_from("<16s4Q3I", data, at + 8)
            name = raw.rstrip(b"\0")
            if name.startswith((b"__PRELINK_", b"__PLK_")):
                require(name not in seen and not (span or size), "changed prelink layout, review required")
                seen.add(name)
                for pos in range(at + 72, at + 72 + 80*n, 80):
                    section, parent, _, size = struct.unpack_from("<16s16sQQ", data, pos)
                    require(parent == raw and not size and
                            section.rstrip(b"\0") not in (b"__kmod_info", b"__kmod_start"),
                            "nonempty or inconsistent prelink section")
        at += length
    require(PRELINK <= seen, "expected the UMI standalone prelink placeholders")
    return len(seen)


def nm_lines(nm, paths, *flags):
    return subprocess.check_output([nm, "--no-sort", *flags, *paths], text=True).splitlines()


def imports(nm, paths):
    # Batch reads of the existing linker manifest. Do not use a shell or a
    # response file. Only absolute names are accepted for these local inputs.
    refs = Counter()
    for pos in range(0, len(paths), 64):
        batch = paths[pos:pos + 64]
        lines = nm_lines(nm, batch, "-guj")
        refs.update(name for name in lines if name and not name.endswith(":"))
    return refs


def symbols(nm, path, wanted):
    found, externals = {}, set()
    for line in nm_lines(nm, [path], "-P"):
        parts = line.rsplit(None, 3)
        require(len(parts) == 4 and len(parts[1]) == 1, "unrecognized llvm-nm output")
        name, kind, address, _ = parts
        if kind.isupper() and kind != "U":
            externals.add(name)
        if name in wanted:
            require(name not in found and kind in "TtSsDdBb", "missing or ambiguous definition")
            found[name] = int(address, 16)
    require(found.keys() == wanted, "expected trust and startup definitions")
    return found, externals


def candidate(nm, path, service, kpi, core, gaps):
    """Summarize one complete relocatable component or unlinked bundle.

    Report only name-level counts. Other libraries may supply imports. No
    assumption about signatures, startup order or trustworthiness is made.
    """
    kind = header(path, {1, 11})
    refs = set(imports(nm, [path]))
    defs = set(nm_lines(nm, [path], "-gUj"))
    return dependency_counts(kind, service, refs, defs, kpi, core, gaps)


def dependency_counts(kind, service, refs, defs, kpi, core, gaps):
    require(defs or refs, "no external symbols in candidate")
    return {
        "format": "object" if kind == 1 else "kext-bundle",
        "imports_registrar": REGISTERS[service] in refs,
        "defines_registrar": REGISTERS[service] in defs,
        "external_imports": len(refs),
        "outside_requested_kpi": len(refs - kpi),
        "among_unresolved_kpi": len(refs & gaps),
        "absent_from_partial_core": len(refs - core),
        "overlapping_core_definitions": len(defs & core),
    }


def read_slice(path):
    require(not path.is_symlink() and path.is_file() and 32 <= path.stat().st_size <= MAX_BYTES,
            "expected a local object or bundle of at most 64 MiB")
    with path.open("rb") as stream:
        data, metadata = select(stream.read(MAX_BYTES + 1))
    return data, metadata


def inspect_candidate(nm, path, service, kpi, core, gaps, companions=()):
    data, metadata = read_slice(path)
    # nm inspects the exact bytes we checked. No implicit host slice selection.
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp).resolve() / "candidate.o"
        snapshot.write_bytes(data)
        result = candidate(nm, snapshot, service, kpi, core, gaps)
        if companions:
            require(len(companions) <= 8 and result["format"] == "object", "expected a small object set")
            objects = [snapshot]
            for index, other in enumerate(companions):
                raw, details = read_slice(other)
                require(details["minimum_ios"] == metadata["minimum_ios"], "mixed deployment versions")
                item = snapshot.with_name(f"part{index}.o")
                item.write_bytes(raw)
                header(item, {1})
                objects.append(item)
            refs = set(imports(nm, objects))
            defs = set()
            for item in objects:
                names = set(nm_lines(nm, [item], "-gUj"))
                require(not defs.intersection(names), "ambiguous group definitions")
                defs.update(names)
            summary = dependency_counts(1, service, refs - defs, defs, kpi, core, gaps)
            summary.update(format="object-set", members=len(objects), internal_names=len(refs & defs))
            result["group_not_linked"] = summary
    return {**metadata, **result}


def audit(report, kpi_path, nm="llvm-nm", image4=None, amfi=None, companions=None):
    """Inspect the report and original objects in a trusted local UMI lab."""
    companions = companions or {}
    inputs = {"image4": image4, "amfi": amfi}
    require(all(key in inputs and (not items or inputs[key]) for key, items in companions.items()),
            "companion supplied without its primary object")
    report = report.resolve()
    standalone = report / "standalone"
    kpi = set(kpi_path.read_text().split())
    trust = {s for s in kpi if re.search(r"img4|image4|amfi|trust_?cache", s, re.I)}
    require(set(REGISTERS.values()) <= trust and "_load_trust_cache" in trust,
            "missing trust KPI declarations")
    gaps = unresolved(report / "direct.log")
    require(gaps == unresolved(report / "combined.log") and gaps.keys() <= kpi and
            all(export and not callers for export, callers in gaps.values()),
            "expected matching, export-only full link failures")
    require(not gaps.keys() & trust, "trust KPI present in unresolved exports")
    core = report / "umi-core.o"
    header(core, {1})
    relevant = trust | ENTRY | set(SLOTS) | {"_trust_cache_runtime_init", "_bsd_init"}
    _, definitions = symbols(nm, core, relevant)
    require(trust <= definitions, "partial link does not define requested trust KPI")
    images = {}
    for name in ("direct", "combined"):
        path = standalone / (name + ".macho")
        header(path, {2})
        addresses, public = symbols(nm, path, relevant)
        require(public == {"__start"}, "unexpected standalone exports, review required")
        data = path.read_bytes()
        inspect(data, addresses)
        images[name] = {"empty_prelink_segments": empty_prelinks(data),
                        "public_trust_symbols": len(public & trust), "entry_only": True}

    paths = [Path(s) for s in (report / "objects.list").read_text().splitlines()]
    require(0 < len(paths) <= 4096 and len(set(paths)) == len(paths) and
            all(p.is_absolute() for p in paths), "expected a unique UMI object list")
    for path in paths:
        header(path, {1})
    refs = imports(nm, paths)
    require(refs[CONTROL] and all(refs[name] for name in SLOTS), "missing UMI control references")
    candidates = {
        service: inspect_candidate(nm, path.absolute(), service, kpi, definitions, gaps.keys(),
                                   companions.get(service, ()))
        for service, path in inputs.items() if path is not None
    }
    return {
        "scope": "umi-arm64-standalone",
        "objects": len(paths), "unresolved_exports": len(gaps),
        "trust_kpi_defined": len(trust), "trust_kpi_unresolved": 0,
        "input_references": {s: refs[s] for s in (*REGISTERS.values(), *SLOTS, CONTROL)},
        "standalone": images, "candidates_not_loaded": candidates,
        "runtime_registration": "unverified", "signature_verification": "not performed",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="trusted local link_umi_core.py report")
    parser.add_argument("kpi", type=Path, help="matching all-kpi.exp")
    parser.add_argument("--nm", default="llvm-nm")
    for service in REGISTERS:
        parser.add_argument("--" + service, type=Path, help="optional authorized local ARM64 object or bundle")
        parser.add_argument("--" + service + "-part", type=Path, action="append", default=[],
                            help="optional related object, for name comparison only")
    args = parser.parse_args()
    try:
        result = audit(args.report, args.kpi, args.nm, args.image4, args.amfi,
                       {"image4": args.image4_part, "amfi": args.amfi_part})
    except (OSError, ValueError, struct.error, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    print("BLOCKED: no prelinked extensions in these diagnostic images. Runtime evidence required.",
          file=sys.stderr)
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
