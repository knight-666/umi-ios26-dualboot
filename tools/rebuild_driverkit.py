"""Rebuild all C++ units from a trusted local UMI build with Xcode IIG outputs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile

if __package__:
    from .report_umi_xnu import arm64_kind, selected
else:
    from report_umi_xnu import arm64_kind, selected


def unpack(archive, digest, names, dest):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError("artifact digest does not match the trusted local build")
    wanted = {n + suffix for n in names for suffix in (".h", ".iig.cpp")}
    with ZipFile(archive) as z:
        entries = z.infolist()
        if (len(entries) != len(wanted) + 1 or set(z.namelist()) != wanted | {"SHA256SUMS"}
                or any(not 0 < i.file_size < 4 * 1024 * 1024 for i in entries)):
            raise ValueError("unexpected or incomplete IIG archive")
        hashes = {name: h for h, name in (s.split() for s in z.read("SHA256SUMS").decode().splitlines())}
        if set(hashes) != wanted:
            raise ValueError("incomplete manifest")
        for file in sorted(wanted):
            data = z.read(file)
            if hashlib.sha256(data).hexdigest() != hashes[file]:
                raise ValueError(f"bad checksum for {file}")
            subdir = "Tests/TestServices" if file.startswith("TestDextRematch.") else "DriverKit"
            target = dest / subdir / file
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as f:
                f.write(data)


def compile_unit(original, build, out, clang, headers):
    meta = json.loads(original.with_suffix(".cpo.json").read_text().strip().rstrip(","))
    args = meta["arguments"]
    if (Path(meta["directory"]) != original.parent or meta["output"] != original.name or
            Path(args[0]).resolve() != clang.resolve() or "-c" not in args or "-xc++" not in args):
        raise ValueError(f"unexpected build command for {original}")
    dest = out / original.relative_to(build)
    dest.parent.mkdir(exist_ok=True, parents=True)
    dep = dest.with_suffix(".d")
    args[0] = str(clang)
    if original.name.endswith(".iig.cpo"):
        replacement = (out / meta["file"]).resolve()
        if not replacement.is_relative_to(out) or not replacement.is_file():
            raise ValueError(f"missing generated source for {original.name}")
        args[args.index(meta["file"])] = str(replacement)
    args[args.index("-o") + 1] = str(dest)
    args[1:1] = ["-I", str(out), "-MD", "-MF", str(dep)]
    if original.name == "bootstrap.cpo":
        # Emit __mod_term_func for the kernel's static destructor, not libc atexit.
        args += ["-mllvm", "-disable-atexit-based-global-dtor-lowering"]
    with dest.with_suffix(".log").open("w") as log:
        rc = subprocess.call(args, cwd=original.parent, stdout=log, stderr=log)
    if rc or arm64_kind(dest) != 1:
        return f"compilation failed for {original.name}"
    deps = dep.read_text().replace("\\\n", " ").split()
    for name in deps:
        path = Path(name)
        if path.name in headers and path.parent.name in ("DriverKit", "TestServices"):
            if not (original.parent / path).resolve().is_relative_to(out):
                return f"{original.name} used old header {path}"
    return None


def rebuild(lab, archive, digest, out, jobs):
    build = lab / "release/BUILD/obj/RELEASE_ARM64_UMI"
    inputs = list(selected(build))
    cpp = [p for p in inputs if p.suffix == ".cpo"]
    names = {p.name.removesuffix(".iig.cpo") for p in cpp if p.name.endswith(".iig.cpo")}
    if len(names) != 19 or "TestDextRematch" not in names:
        raise ValueError("expected the 19 XNU 12377 definitions")
    if any(p.suffix == ".o" and p.with_suffix(".d").exists()
           and "DriverKit/" in p.with_suffix(".d").read_text() for p in inputs):
        raise ValueError("C dependencies changed; regenerate the full build")
    out.mkdir()
    unpack(archive, digest, names, out)
    clang = lab / "llvm20/usr/lib/llvm-20/bin/clang"
    headers = {name + ".h" for name in names}
    with ThreadPoolExecutor(jobs) as pool:
        errors = [e for e in pool.map(lambda p: compile_unit(p, build, out, clang, headers), cpp) if e]
    if errors:
        raise RuntimeError("\n".join(errors))
    print(f"Compiled {len(cpp)} C++ objects including {len(names)} IIG files")
    profile = lab / "runtime-v1/profile.o"
    if arm64_kind(profile) != 1:
        raise ValueError("build the profiling runtime first")
    missing = []
    with (out / "updated.list").open("x") as f:
        for p in inputs:
            obj = out / p.relative_to(build) if p in cpp else p
            if arm64_kind(obj) == 1:
                print(obj, file=f)
            else:
                missing.append(p.name)
        print(profile, file=f)
    print("Still unavailable:", sorted(missing))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256", help="SHA-256 recorded at generation time, without a prefix")
    parser.add_argument("output", type=Path)
    parser.add_argument("-j", type=int, default=6)
    args = parser.parse_args()
    lab = Path.cwd()
    os.environ["LD_LIBRARY_PATH"] = str(lab / "llvm20/usr/lib/x86_64-linux-gnu")
    rebuild(lab, args.archive, args.sha256, args.output.resolve(), args.j)
