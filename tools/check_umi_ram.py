"""Compare a proposed UMI RAM window with static reservations in stock DTBs."""
import argparse
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from .check_umi_boot import check_tree, trees
else:
    from check_umi_boot import check_tree, trees


def interval(base, size):
    if base < 0 or size <= 0 or base + size > 1 << 64:
        raise ValueError("invalid 64-bit interval")
    return base, base + size


def ranges(cells):
    if not cells or len(cells) % 4 or any(not 0 <= n < 1 << 32 for n in cells):
        raise ValueError("expected 64-bit address and size pairs")
    for i in range(0, len(cells), 4):
        a, b, c, d = cells[i:i+4]
        yield interval((a << 32) | b, (c << 32) | d)


def overlaps(left, right):
    return left[0] < right[1] and right[0] < left[1]


def inspect(path, window):
    def get(*args):
        return subprocess.check_output(["fdtget", *args], text=True).split()

    def cells(node, key):
        return tuple(map(int, get("-t", "u", path, node, key)))

    root = "/reserved-memory"
    for parent in ("/", root):
        if cells(parent, "#address-cells") != (2,) or cells(parent, "#size-cells") != (2,):
            raise ValueError("unsupported memory cell format")
    if cells(root, "ranges"):
        raise ValueError("translated reservation addresses require a separate review")
    memory = cells("/memory", "reg")
    banks = [] if memory == (0, 0, 0, 0) else list(ranges(memory))
    fixed, unknown, conflicts = [], [], []
    for name in get("-l", path, root):
        node = root + "/" + name
        keys = get("-p", path, node)
        if "status" in keys and get("-t", "s", path, node, "status") == ["disabled"]:
            continue
        if "reg" not in keys:
            unknown.append(name)
            continue
        for block in ranges(cells(node, "reg")):
            fixed.append(block)
            if overlaps(window, block):
                conflicts.append((name, block))
    print(f"{path.name}: {len(fixed)} fixed ranges, {len(unknown)} without fixed addresses")
    for name, (lo, hi) in conflicts:
        print(f"  OVERLAP {name} [0x{lo:x}, 0x{hi:x})")
    if conflicts:
        return "conflict"
    if not banks:
        print("  /memory/reg is a placeholder; actual RAM bounds unknown")
    elif not any(lo <= window[0] and window[1] <= hi for lo, hi in banks):
        print("  window not contained in any declared RAM bank")
        return "conflict"
    return "inconclusive" if not banks or unknown else "no-static-overlap"


def check(image, base, size):
    window = interval(base, size)
    if base % 16384 or size % 16384:
        raise ValueError("expected a 16 KiB aligned start and size")
    states = []
    with tempfile.TemporaryDirectory(prefix="umi-memory-") as tmp, image.open("rb") as stream:
        for i, tree in enumerate(trees(stream)):
            path = Path(tmp) / f"tree-{i}.dtb"
            path.write_bytes(tree)
            if check_tree(path):
                states.append(inspect(path, window))
    if not states:
        raise ValueError("no UMI reference trees")
    print("Static DTB check only. Cannot certify a live boot memory map.")
    if "conflict" in states:
        return 1
    return 2 if "inconclusive" in states else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("base", type=lambda x: int(x, 0))
    parser.add_argument("size", type=lambda x: int(x, 0))
    args = parser.parse_args()
    try:
        raise SystemExit(check(args.image, args.base, args.size))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
