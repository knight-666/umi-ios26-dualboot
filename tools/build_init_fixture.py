"""Build the exact user-image read fixture locally, without installing it."""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

if __package__:
    from .build_umi_platform import APFS_INIT_SHA256
    from .inspect_apfs import Container
else:
    from build_umi_platform import APFS_INIT_SHA256
    from inspect_apfs import Container

SOURCE = Path(__file__).resolve().parents[1] / "tests/umi_init.c"
GENERATOR = "3595dab647b4161650d2a3c62d2a4b79b2217b64ee6fdfc576f49bc99db67a7f"
PROGRAM = "a3a8fc49cc7f24348ce56c8289edb54410135a8f283ededce69a87ad537b18d7"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def inspect_program(data):
    """Check only this pinned little-endian Mach-O. No signer is authenticated."""
    require(len(data) == 50096 and struct.unpack_from("<8I", data) ==
            (0xfeedfacf, 0x100000c, 0, 2, 16, 1040, 0x200085, 0), "unexpected program header")
    offset, end = 32, 32 + 1040
    cmds = {}
    for _ in range(16):
        require(offset + 8 <= end, "short command header")
        kind, size = struct.unpack_from("<II", data, offset)
        require(size >= 8 and size % 8 == 0 and offset + size <= end, "invalid command length")
        cmds.setdefault(kind, []).append(data[offset:offset + size])
        offset += size
    require(offset == end, "load command count mismatch")

    def command(kind, size):
        items = cmds.get(kind, ())
        require(len(items) == 1 and len(items[0]) == size, "missing or ambiguous command")
        return items[0]

    for kind, size, at, expected in (
            (14, 32, 12, b"/usr/lib/dyld"), (12, 56, 24, b"/usr/lib/libSystem.B.dylib")):
        load = command(kind, size)
        require(struct.unpack_from("<I", load, 8)[0] == at and load[at:].rstrip(b"\0") == expected,
                "unexpected loader dependency")
    require(struct.unpack_from("<I", command(50, 32), 8)[0] == 2, "expected iOS")
    require(struct.unpack_from("<Q", command(0x80000028, 24), 8)[0] == 16384,
            "unexpected program entry")
    require(struct.unpack_from("<II", command(29, 16), 8) == (49552, 544),
            "unexpected signature range")
    require(struct.unpack_from(">5I", data, 49552) == (0xfade0cc0, 544, 1, 0, 24),
            "expected a single CodeDirectory")
    cd = data[49576:]
    require(struct.unpack_from(">9I4B", cd) ==
            (0xfade0c02, 520, 0x20400, 0x20002, 104, 88, 0, 13, 49552, 32, 2, 0, 12),
            "unsupported CodeDirectory")
    for i in range(13):
        page = data[4096*i:min(4096*(i + 1), 49552)]
        require(hashlib.sha256(page).digest() == cd[104+32*i:136+32*i], f"page {i} differs")
    require(hashlib.sha256(data).hexdigest() == PROGRAM, "different program build")


def inspect_disk(path):
    require(path.is_file() and path.stat().st_size == 4194304, "expected a 4 MiB test image")
    with path.open("rb") as stream:
        c = Container(stream, 4194304)
        c.report()
        inspect_program(c.read_file("/sbin/umi-init"))
        for name in ("/sbin/launchd", "/usr/lib/dyld", "/usr/lib/libSystem.B.dylib"):
            try:
                c.read_file(name)
            except FileNotFoundError:
                continue
            raise ValueError("unexpected extra program on test disk")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == APFS_INIT_SHA256, "unexpected disk")


def build(sdk, generator, output):
    sdk, generator = sdk.resolve(), generator.resolve()
    require(sdk.is_dir() and generator.is_file(), "local SDK and mkapfs.py required")
    require(hashlib.sha256(generator.read_bytes()).hexdigest() == GENERATOR, "unknown image builder")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        (stage / "root/sbin").mkdir(parents=True)
        (stage / SOURCE.name).write_bytes(SOURCE.read_bytes())
        subprocess.run(["clang", "-target", "arm64-apple-ios16.5", "-isysroot", sdk, "-Os",
                        "-fno-ident", "-Wall", "-Wextra", "-Werror", "-c", SOURCE.name,
                        "-o", "umi_init.o"], cwd=tmp, check=True)
        program = stage / "root/sbin/umi-init"
        subprocess.run(["ld64.lld", "-arch", "arm64", "-platform_version", "ios", "16.5", "16.5",
                        "-syslibroot", sdk, "-lSystem", "-e", "_main", "-adhoc_codesign", "-no_uuid",
                        "-o", "root/sbin/umi-init", "umi_init.o"], cwd=tmp, check=True)
        program.chmod(0o755)
        inspect_program(program.read_bytes())
        subprocess.run([sys.executable, generator, "-o", "init.apfs", "TEST=root"], cwd=tmp, check=True)
        image = stage / "init.apfs"
        inspect_disk(image)
        with output.open("xb") as f:
            f.write(image.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdk", type=Path)
    parser.add_argument("mkapfs", type=Path)
    parser.add_argument("output", type=Path)
    opts = parser.parse_args()
    os.umask(0o022)
    build(opts.sdk, opts.mkapfs, opts.output)
    print("APFS fixture verified: 13 ad-hoc code slots. No signer identity or process launch.")
