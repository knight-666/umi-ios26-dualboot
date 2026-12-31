"""Inventory code symbols in a local standalone direct.macho. Never execute it."""
import argparse
import json
from pathlib import Path
import struct

if __package__:
    from .ram_executable import inspect
else:
    from ram_executable import inspect

# Exact Mach-O labels. APFS UUID helpers are deliberately separate from mounts.
GROUPS = {
    "bsd_root": ("_bsd_init", "_IOFindBSDRoot", "_IORamDiskBSDRoot", "_vfs_mountroot"),
    "device_registration": ("_bdevsw_add", "_cdevsw_add", "_devfs_make_node"),
    "memory_device": ("_mdevadd", "_mdevlookup", "_mdevgetrange", "_mdevstrategy", "_mdevrw"),
    "image_and_vfs": ("_imageboot_setup", "_imageboot_mount_image", "_vfs_fsadd"),
    "apfs_metadata": ("_IOGetApfsPrebootUUID", "_IOGetAssociatedApfsVolgroupUUID"),
    "thyme_filesystems": ("_apfs_mountroot", "_apfs_mount", "_apfs_mount_common", "_ramfs_mount"),
    "thyme_storage": ("_hakios_ufs_init", "_hakios_ufs_read_partition",
                      "_ufs_read_mailbox", "_ufs_read_native"),
}
MARKERS = {name.encode(): name for group in GROUPS.values() for name in group}
MARKERS.update({b"__start": "__start", b"_start_first_cpu": "_start_first_cpu"})
MAX_SIZE = 64 << 20


def tables(data):
    """Locate file-backed code and nlist_64 records before checking the entry."""
    if not 32 <= len(data) <= MAX_SIZE:
        raise ValueError("invalid standalone size")
    magic, cpu, sub, kind, count, size = struct.unpack_from("<6I", data)
    end = 32 + size
    if (magic, cpu, sub, kind) != (0xfeedfacf, 0x100000c, 0, 2) or end > len(data):
        raise ValueError("expected an ARM64 Mach-O executable")
    at, sections = 32, 0
    text = symbols = linkedit = None
    for _ in range(count):
        if at + 8 > end:
            raise ValueError("missing command")
        cmd, length = struct.unpack_from("<II", data, at)
        if length < 8 or length % 8 or at + length > end:
            raise ValueError("bad command length")
        if cmd == 2:  # LC_SYMTAB
            if length != 24 or symbols is not None:
                raise ValueError("invalid symbol command")
            symbols = struct.unpack_from("<4I", data, at + 8)
        if cmd == 0x19:  # LC_SEGMENT_64
            if length < 72:
                raise ValueError("short segment")
            name, va, _, off, span, _, prot, n = struct.unpack_from("<16s4Q3I", data, at + 8)
            if length != 72 + 80 * n or off + span > len(data):
                raise ValueError("bad segment extent")
            name = name.rstrip(b"\0")
            if name == b"__LINKEDIT":
                if linkedit is not None or off < end:
                    raise ValueError("invalid link edit segment")
                linkedit = off, off + span
            if name == b"__TEXT_EXEC" and prot == 5:
                for i in range(n):
                    sect, seg, addr, size, pos, flags = struct.unpack_from(
                        "<16s16sQQI12xI", data, at + 72 + i * 80)
                    if sect.rstrip(b"\0") != b"__text":
                        continue
                    if (text or seg.rstrip(b"\0") != name or pos < max(off, end)
                            or flags & 0xff or not flags & 0x80000000
                            or pos + size > off + span or addr != va + pos - off):
                        raise ValueError("bad text section")
                    text = sections + i + 1, addr, addr + size
            sections += n
        at += length
    if at != end or not (symbols and text and linkedit):
        raise ValueError("missing standalone text, link edit or symbol table")
    sym, total, strings, size = symbols
    if not (linkedit[0] <= sym < sym + 16 * total <= strings < strings + size <= linkedit[1]):
        raise ValueError("bad symbol or string table extent")
    return text, symbols


def inventory(data):
    (section, start, end), (sym, total, strings, size) = tables(data)
    code = {}
    for i in range(total):
        index, kind, sect, _, addr = struct.unpack_from("<IBBHQ", data, sym + i * 16)
        if kind & 0xe0:  # debug record
            continue
        if (kind & 0x0e) in (0, 0x0c):  # N_UNDF or N_PBUD, inconsistent with this build
            raise ValueError("unresolved dependency in standalone symbol table")
        if index >= size:
            raise ValueError("bad symbol name offset")
        if kind & 0x0e != 0x0e or sect != section:  # N_SECT in __TEXT_EXEC,__text
            continue
        pos = strings + index
        stop = data.find(b"\0", pos, min(strings + size, pos + 4096))
        if stop < 0:
            raise ValueError("invalid or oversized code symbol")
        name = MARKERS.get(bytes(data[pos:stop]))
        if name:
            if not start <= addr <= end - 4 or addr % 4 or name in code:
                raise ValueError("ambiguous or invalid code marker")
            code[name] = addr
    # Reuse the loader's static command allowlist, segment and first-branch checks.
    inspect(data, code)
    return {
        "scope": "standalone_static_symbols_only",
        "symbol_records": total,
        "undefined_records": 0,
        "dynamic_library_loads": 0,
        "groups": {
            group: {"found": [s for s in names if s in code],
                    "not_seen": [s for s in names if s not in code]}
            for group, names in GROUPS.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    path = parser.parse_args().kernel
    try:
        if not path.is_file() or not 32 <= path.stat().st_size <= MAX_SIZE:
            raise ValueError("expected a regular standalone kernel file up to 64 MiB")
        with path.open("rb") as stream:
            report = inventory(stream.read(MAX_SIZE + 1))
    except OSError:
        parser.error("cannot read kernel file")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
