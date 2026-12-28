"""Count arm64 Mach-O object files and check for a separate linked kernel."""
import argparse
from collections import Counter
from pathlib import Path
import struct
import subprocess
import tempfile

EXTRA = ("lastkerneldataconst.o", "lastkernelconstructor.o", "nonlto.o", "version.o")
COMPONENTS = ("osfmk", "bsd", "pexpert", "libkern", "libsa", "iokit", "san", "security")


def arm64_kind(path):
    if path.is_symlink() or not path.is_file():
        return None
    with path.open("rb") as f:
        header = f.read(32)
    if len(header) < 32:
        return None
    magic, cpu, _, kind, commands, size, _, _ = struct.unpack("<8I", header)
    if (magic, cpu) != (0xFEEDFACF, 0x0100000C):
        return None
    if not commands or size < 8 * commands or 32 + size > path.stat().st_size:
        return None
    return kind


def selected(build):
    """Read the current config's literal OBJS lists, never a stale link.filelist."""
    for component in COMPONENTS:
        folder = build / component / "RELEASE"
        lines = (folder / "Makefile").read_text().replace("\\\n", " ").splitlines()
        line, = [s for s in lines if s.startswith("OBJS=")]
        for name in line[5:].split():
            if Path(name).name != name or not name.endswith((".o", ".cpo")):
                raise ValueError(f"unexpected object: {name}")
            yield folder / name


def inventory(objroot, archive=None, filelist=None, ar="llvm-ar-18"):
    build = objroot.resolve() / "RELEASE_ARM64_UMI"
    inputs = list(selected(build))
    extra = [build / name for name in EXTRA]
    missing = [p for p in inputs + extra if arm64_kind(p) != 1]
    present = [p for p in inputs + extra if p not in missing]
    if len(set(present)) != len(present):
        raise ValueError("duplicate build inputs")
    print("Selected ARM64 objects:", len(present), "of", len(inputs + extra))
    for p in missing:
        print("Unavailable:", p.relative_to(build))
    if filelist:
        with filelist.open("x") as f:
            for p in present:
                if p not in extra:
                    print(p, file=f)
    if archive:
        make_archive(present, archive, ar)
    return missing


def make_archive(present, archive, ar):
    if not present or archive.suffix != ".a" or archive.exists():
        raise ValueError("need objects and a new .a file")
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        out = Path(tmp) / "objects.a"
        subprocess.run([ar, "--format=darwin", "rcsD", out, *present], check=True)
        names = subprocess.check_output([ar, "t", out], text=True).splitlines()
        if Counter(names) != Counter(p.name for p in present):
            raise ValueError("archive member mismatch")
        out.rename(archive)
    print("Diagnostic object archive only:", archive)


def report(objroot):
    build = objroot / "RELEASE_ARM64_UMI"
    if not build.is_dir():
        raise FileNotFoundError(build)
    counts = Counter()
    found = set()
    for f in build.rglob("*"):
        if f.suffix in {".o", ".cpo"} and arm64_kind(f) == 1:
            counts["link" if f.parent == build else f.relative_to(build).parts[0]] += 1
            if f.parent == build / "pexpert/RELEASE":
                found.add(f.name)
    missing = {"pe_init.o", "umi26_early.o", "umi26_board.o"} - found
    linked = any(arm64_kind(d / "mach.release.umi") == 2 for d in (objroot, build))
    return counts, sorted(missing), linked


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("objroot", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--filelist", type=Path)
    parser.add_argument("--ar", default="llvm-ar-18")
    args = parser.parse_args()
    counts, missing, linked = report(args.objroot)
    print("ARM64 Mach-O objects:", sum(counts.values()), dict(sorted(counts.items())))
    print("Missing UMI platform objects:", missing)
    unavailable = inventory(args.objroot, args.archive, args.filelist, args.ar)
    print("mach.release.umi ARM64 executable header:", linked)
    print("Header inventory only. Does not validate linkage, freshness or bootability.")
    raise SystemExit(1 if missing or unavailable or not linked else 0)
