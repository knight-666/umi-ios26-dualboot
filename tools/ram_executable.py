"""Strict static ARM64 link for a local no-kext diagnostic, never an install image."""
import struct
import subprocess
from pathlib import Path

BASE = 0xfffffff004000000
LIMIT = 0x1f0000000


def core_flags(flags, build, exports):
    # Keep all aliases, protections, layout and entry. The full KPI verification
    # has already run. The standalone image advertises no extension symbol sets.
    original = list(flags)
    i = original.index("-exported_symbols_list")
    if Path(original[i + 1]) != build / "all-kpi.exp":
        raise ValueError("unexpected kernel export source")
    original[i + 1] = str(exports)
    marker = ["-sectcreate", "__LINKINFO", "__symbolsets", str(build / "symbolsets.plist"),
              "-segprot", "__LINKINFO", "r--", "r--"]
    if len(original) < len(marker) or list(map(Path, original[-len(marker):])) != list(map(Path, marker)):
        raise ValueError("unexpected symbol set layout")
    return original[:-len(marker)]


def inspect(data, symbols):
    if len(data) < 32 or len(data) > 0x4000000:
        raise ValueError("invalid RAM payload size")
    magic, cpu, sub, kind, count, size, flags, _ = struct.unpack_from("<8I", data)
    if ((magic, cpu, sub, kind) != (0xfeedfacf, 0x100000c, 0, 2)
            or not flags & 1 or 32 + size > len(data) or count > size // 8):
        raise ValueError("expected an ARM64 MH_EXECUTE without undefined symbols")
    start, pc, segments, text = 32, None, [], None
    for _ in range(count):
        if start + 8 > 32 + size:
            raise ValueError("truncated load command")
        cmd, n = struct.unpack_from("<II", data, start)
        if n < 8 or n % 8 or start + n > 32 + size:
            raise ValueError("invalid load command size")
        if cmd == 0x19:
            if n < 72:
                raise ValueError("short segment")
            name, va, span, off, length, maximum, prot, sections, _ = struct.unpack_from(
                "<16s4Q4I", data, start + 8)
            name = name.rstrip(b"\0")
            if (n != 72 + 80 * sections or off + length > len(data) or length > span or
                    prot & ~maximum or maximum & 6 == 6 or name == b"__LINKINFO"):
                raise ValueError("invalid segment or extension metadata")
            if span:
                if (va < BASE + 0x3000000 or va + span > BASE + LIMIT or
                        (va | span) & 0x3fff or any(a < va + span and va < b for a, b in segments)):
                    raise ValueError("overlapping, misaligned or out-of-window segment")
                segments.append((va, va + span))
                if name == b"__TEXT_EXEC" and prot == 5:
                    if text is not None:
                        raise ValueError("duplicate executable text")
                    text = (va, off, length)
        elif cmd == 5:
            if pc is not None or n != 288 or struct.unpack_from("<II", data, start + 8) != (6, 68):
                raise ValueError("invalid ARM64 thread command")
            pc, = struct.unpack_from("<Q", data, start + 16 + 32 * 8)
        elif cmd not in (2, 0xb, 0x1b, 0x32, 0x2a, 0x26):
            raise ValueError(f"unexpected static image command {cmd:#x}")
        start += n
    if start != 32 + size or pc is None or pc != symbols.get("__start") or pc % 4:
        raise ValueError("unexpected entry point")
    if text is None:
        raise ValueError("missing executable text")
    va, off, length = text
    if not va <= pc <= va + length - 4:
        raise ValueError("entry outside file-backed code")
    word, = struct.unpack_from("<I", data, off + (pc - va))
    delta = ((word & 0x3ffffff) ^ 0x2000000) - 0x2000000
    target = pc + delta * 4
    if (word >> 26 != 5 or target != symbols.get("_start_first_cpu") or
            not va <= target <= va + length - 4):
        raise ValueError("unexpected first CPU branch")
    return pc, target


def standalone(ld, nm, build, out, flags, manifest, core):
    dest = out / "standalone"
    dest.mkdir()
    exports = dest / "entry.exp"
    exports.write_text("__start\n")
    cmd = ld + ["-ios_version_min", "16.5", *core_flags(flags, build, exports)]
    for name, sources in (("direct", ["-filelist", manifest]), ("combined", [core])):
        image = dest / (name + ".macho")
        with (dest / (name + ".log")).open("xb") as log:
            subprocess.run(cmd + ["-o", image, *sources], cwd=build, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        if subprocess.check_output([nm, "-u", image]).strip():
            raise ValueError("undefined reference in standalone image")
        exports_seen = subprocess.check_output([nm, "-gU", image], text=True).splitlines()
        if len(exports_seen) != 1 or exports_seen[0].split()[-1] != "__start":
            raise ValueError("unexpected external symbol set")
        needed = {"__start", "_start_first_cpu", "_arm_vm_init", "_ml_enable_monitor",
                  "_sart_bootstrap", "_sysctl_hw_engineering_sample", "_umi26_check_early",
                  "_bsd_init", "_umi26_buttons_start", "_umi26_touch_start"}
        symbols = {}
        for line in subprocess.check_output([nm, image], text=True).splitlines():
            columns = line.split()
            if len(columns) == 3 and columns[2] in needed:
                symbols[columns[2]] = int(columns[0], 16)
        if set(symbols) != needed:
            raise ValueError("missing UMI startup or platform symbols")
        pc, target = inspect(image.read_bytes(), symbols)
        print(f"{name}: offline no-kext MH_EXECUTE, {image.stat().st_size} bytes, "
              f"__start {pc:#x} -> _start_first_cpu {target:#x}. Not boot-tested.")
