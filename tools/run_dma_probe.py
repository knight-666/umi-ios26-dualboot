"""Run the SM8250 stream classifier in an isolated ARM64 emulator."""
from collections import defaultdict
from pathlib import Path
import struct

if __package__:
    from .run_xnu_probe import layout, run
else:
    from run_xnu_probe import layout, run

OUT = Path(__file__).resolve().parents[1] / "out/umi26-dma"
INVALID, CONFLICT = 0xffffffff, 0xfffffffe
ADDRESS = 0x72000000


def expand(rows):
    """Independent oracle: enumerate ignored bits instead of comparing masked IDs."""
    owners = defaultdict(set)
    for unit, client, sid, mask in rows:
        if unit not in (1, 2) or not 1 <= client <= 256 or sid > 65535 or mask > 65535:
            raise ValueError("unsupported diagnostic input")
        if mask.bit_count() > 8:
            raise ValueError("mask too wide for this bounded test")
        subset = mask
        while True:
            owners[unit, (sid & ~mask) | subset].add(client)
            if not subset:
                break
            subset = (subset - 1) & mask
    return owners


def verify(binary, data):
    if not 0 < len(data) <= 4096 or len(data) % 16:
        raise ValueError("expected 1 to 256 complete stream declarations")
    regions, entry = layout(binary, data_region=b"__TEXT")
    checks = 0

    def check(table, unit, sid, expected, count=None, ptr=ADDRESS):
        nonlocal checks
        mem = dict(regions)
        mem[b"fixture"] = ADDRESS, 4096, 1, table
        actual = run(mem, entry, ptr, len(table)//16 if count is None else count, unit, sid)
        if actual != expected:
            raise RuntimeError(f"controller {unit} stream {sid}: expected {expected}, got {actual}")
        checks += 1

    owners = expand(struct.iter_unpack("<4I", data))
    if any(len(clients) != 1 for clients in owners.values()):
        raise ValueError("different reference nodes match the same controller and stream")
    if len(owners) > 1024:
        raise ValueError("too many combinations for this test")
    for (unit, sid), clients in owners.items():
        check(data, unit, sid, next(iter(clients)))
    for unit in (1, 2):
        missing = next(i for i in range(65536) if (unit, i) not in owners)
        check(data, unit, missing, 0)
    check(data, 0, 0, INVALID)
    check(data, 2, 65536, INVALID)
    check(data, 1, 0, INVALID, count=0)
    check(data, 1, 0, INVALID, count=257)
    check(data, 1, 0, INVALID, ptr=0)

    def row(unit, client, sid, mask):
        return struct.pack("<4I", unit, client, sid, mask)

    sample = row(1, 1, 5, 1)
    check(sample + row(1, 1, 4, 0), 1, 4, 1)
    check(sample + row(2, 2, 4, 0), 2, 4, 2)
    check(sample + row(1, 2, 4, 0) + sample, 1, 4, CONFLICT)
    for bad in ((3, 2, 0, 0), (1, 0, 4, 0), (1, 257, 0, 0),
                (1, 2, 65536, 0), (1, 2, 0, 65536)):
        check(sample + row(*bad), 1, 4, INVALID)
    print(f"ARM64: {checks} checks passed, including {len(owners)} declared controller/stream pairs.")
    print("Direct declarations only. No page tables or hardware were accessed.")


if __name__ == "__main__":
    verify((OUT / "routes.macho").read_bytes(), (OUT / "routes.bin").read_bytes())
