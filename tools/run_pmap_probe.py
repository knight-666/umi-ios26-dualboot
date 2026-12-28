"""Run the isolated XNU memory-boundary fixture in Unicorn, never on a phone."""
from pathlib import Path
import argparse

if __package__:
    from .run_xnu_probe import layout, run
else:
    from run_xnu_probe import layout, run


def cases():
    page = 1 << 14
    for start, count in ((0x80000000, 3), (0xffffc000, 2), (0x180000000, 1), (0x200000000, 0)):
        end = start + page * count
        for address in sorted({start - 1, start, start + page - 1, start + page,
                               end - 1, end, end + 1, 0, (1 << 64) - 1}):
            yield (0, start, end, address), int(start <= address < end)
        for number in sorted({start // page - 1, start // page, end // page - 1,
                              end // page, 0, (1 << 32) - 1}):
            yield (1, start, end, number), int(start <= number * page < end)
    for op, value in ((2, 39), (3, 39), (4, 32 << 20)):
        yield (op, 0, 0, 0), value


def check(binary):
    regions, entry = layout(binary.read_bytes(), data_region=b"__DATA_CONST")
    checks = list(cases())
    for args, expected in checks:
        actual = run(regions, entry, *args)
        if actual != expected:
            raise RuntimeError(f"pmap {args}: expected {expected}, got {actual}")
    print(f"PASS: {len(checks)} ARM64 checks, synthetic memory bounds only")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    check(parser.parse_args().binary)
