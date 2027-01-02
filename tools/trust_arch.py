"""Read-only selection of one iOS ARM64 ALL object for the UMI symbol audit.

No binary translation. Never treat ARM64e, macOS, or simulator slices as
fallbacks. The result describes the container, not the service ABI or policy.
"""
import struct

ARM64 = 0x0100000C
MAX = 64 << 20
FAT = {b"\xca\xfe\xba\xbe": ">5I", b"\xca\xfe\xba\xbf": ">IIQQII"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def check_relocations(data, offset, count):
    require(offset <= len(data) and count <= (len(data)-offset)//8, "bad relocation range")
    for pos in range(offset+4, offset+count*8, 8):
        kind = data[pos+3] >> 4
        require(kind != 11, "authenticated pointer relocation requires separate review")
        require(kind <= 10, "unknown ARM64 relocation")


def thin(data, arch=None):
    require(len(data) >= 32, "short Mach-O")
    magic, cpu, sub, kind, count, size, _, _ = struct.unpack_from("<8I", data)
    require(magic == 0xfeedfacf and cpu == ARM64 and kind in (1, 11), "expected ARM64 object or bundle")
    require(arch is None or arch == (cpu, sub), "inconsistent fat architecture")
    require(0 < count <= 4096 and 8*count <= size <= len(data)-32, "invalid command area")
    pos, end, minimum = 32, 32 + size, None
    for _ in range(count):
        require(pos + 8 <= end, "missing command")
        cmd, n = struct.unpack_from("<II", data, pos)
        require(n >= 8 and not n % 8 and pos + n <= end, "command overrun")
        if sub == 0 and cmd == 0x19:
            require(n >= 72, "short segment")
            sections, = struct.unpack_from("<I", data, pos+64)
            require(n == 72 + 80*sections, "bad section table")
            for sec in range(pos+72, pos+n, 80):
                require(not data[sec:sec+16].startswith(b"__auth"), "authenticated section")
                check_relocations(data, *struct.unpack_from("<II", data, sec+56))
        if sub == 0 and cmd == 0xb:
            require(n == 80, "bad dynamic symbol table")
            for at in (64, 72):
                check_relocations(data, *struct.unpack_from("<II", data, pos+at))
        if sub == 0 and cmd == 0x80000034:
            raise ValueError("chained fixups require separate review")
        if cmd in (0x24, 0x25, 0x2f, 0x30, 0x32):
            require(minimum is None, "ambiguous platform")
            if cmd == 0x32:
                require(n >= 24, "short build version")
                platform, minimum, _, tools = struct.unpack_from("<4I", data, pos+8)
                require(platform == 2 and n == 24+tools*8, "expected iOS device build")
            else:
                require(n == 16 and cmd == 0x25, "expected minimum iPhone OS")
                minimum, = struct.unpack_from("<I", data, pos+8)
        pos += n
    require(pos == end and minimum, "missing iOS version or trailing commands")
    return sub, kind, minimum


def select(data):
    require(32 <= len(data) <= MAX, "invalid candidate size")
    data = bytes(data)
    fmt = FAT.get(data[:4])
    records = []
    if fmt:
        count, = struct.unpack_from(">I", data, 4)
        step = struct.calcsize(fmt)
        table_end = 8 + count * step
        require(1 <= count <= 32 and table_end <= len(data), "bad fat table")
        used = set()
        for idx in range(count):
            cpu, sub, offset, size, align, *reserved = struct.unpack_from(fmt, data, 8 + idx*step)
            require(not any(reserved) and align <= 30 and offset % (1 << align) == 0 and
                    table_end <= offset and 32 <= size <= len(data)-offset, "bad fat slice")
            require((cpu, sub) not in used and all(offset+size <= a or b <= offset for a, b, _ in records),
                    "duplicate or overlapping slices")
            used.add((cpu, sub))
            records.append((offset, offset+size, (cpu, sub)))
    else:
        records.append((0, len(data), None))

    selected = None
    seen_e = False
    for lo, hi, arch in records:
        if arch is not None and arch[0] != ARM64:
            continue
        part = data[lo:hi]
        sub, kind, minimum = thin(part, arch)
        if sub & 0xffffff == 2:
            seen_e = True
        if sub == 0:
            require(minimum <= 0x1a0602, "minimum system newer than 26.6.2")
            version = f"{minimum >> 16}.{(minimum >> 8) & 255}.{minimum & 255}"
            selected = part, {"container": "universal" if fmt else "thin", "arch": "arm64-all",
                              "minimum_ios": version, "slices": len(records)}
    require(selected is not None, "ARM64e needs separate hardware and ABI support" if seen_e
            else "no exact ARM64 ALL slice")
    selected[1]["also_has_arm64e"] = seen_e
    return selected
