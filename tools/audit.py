"""Host-only comparison for the umi port. No device access or repository code execution."""
import argparse
import json
import re
from pathlib import Path

BLOCK = 4096
USB_LIMIT = (1 << 32) - 1
ROOT_MIN = 600_000
ROOT_MAX = 1_374_208
SLOT_START = 2_042_368
STATE_BLOCK = SLOT_START + 2 * 24_576
UPSTREAM_VAR_BLOCK = 3_145_728
LMI_SYSTEM_LIMIT_BLOCKS = 4_194_304  # Builder's size ceiling, not a verified device offset.


def assess(size):
    """Model a raw, uncompressed-address-space APFS container at darwin offset 0.

    These are independent checks of numbers from different projects.
    They cannot determine whether any device or filesystem is safe to use.
    """
    if type(size) is not int or size <= 0:
        raise ValueError("expected a positive byte count")
    return {
        "bytes": size,
        "aligned_4k": size % BLOCK == 0,
        "usb_single_transfer_excess_bytes": max(size - USB_LIMIT, 0),
        "within_umi_menu_size_range": (
            size % BLOCK == 0 and ROOT_MIN * BLOCK <= size <= ROOT_MAX * BLOCK
        ),
        "overlaps_old_slots_if_placed_at_zero": size > SLOT_START * BLOCK,
        "overlaps_old_state_if_placed_at_zero": size > STATE_BLOCK * BLOCK,
        "overlaps_upstream_12gib_data_if_placed_at_zero": size > UPSTREAM_VAR_BLOCK * BLOCK,
        "exceeds_lmi_system_limit": size > LMI_SYSTEM_LIMIT_BLOCKS * BLOCK,
    }


def structure(source, name):
    match = re.search(r"struct\s+" + name + r"\s*\{([^{}]+)\};", source)
    if not match:
        raise ValueError("unsupported structure " + name)
    return match[1]


def constant(source, name):
    match = re.search(r"(?m)^\+?#define\s+" + name + r"\s+(0x[\da-fA-F]+|\d+)[uUlL]*\b", source)
    if not match:
        raise ValueError("missing numeric define " + name)
    return int(match[1], 0)


def boot_layout(source):
    """Walk the fixed-width C fields in these two headers, using AArch64 alignment."""
    sizes = {"uint16_t": 2, "uint32_t": 4, "uint64_t": 8}
    line = constant(source, "BOOT_LINE_LENGTH")
    offsets = {}
    end = 0
    for field in structure(source, "boot_args").split(";"):
        field = " ".join(field.split())
        if not field:
            continue
        if field == "struct boot_video video":
            video = " ".join(structure(source, "boot_video").split())
            if not re.fullmatch(r"uint64_t \w+(?:, \w+){5};", video):
                raise ValueError("unknown boot_video definition")
            name, align, length = "video", 8, 48
        elif field == "char commandLine[BOOT_LINE_LENGTH]":
            name, align, length = "commandLine", 1, line
        else:
            kind, name = field.split()
            align = length = sizes[kind]
        pos = (end + align - 1) // align * align
        offsets[name] = pos
        end = pos + length
    return {"line": line, "flags": offsets["bootFlags"], "actual_memory": offsets["memSizeActual"],
            "struct_bytes": (end + 7) // 8 * 8}


def compare_kernel(lmi, cas):
    def tree(repo):
        root = repo / "kernel"
        if not root.is_dir():
            raise ValueError("expected kernel/ in each checkout")
        return {f.relative_to(root).as_posix(): f for f in root.rglob("*") if f.is_file()}
    a, b = tree(lmi), tree(cas)
    common = a.keys() & b.keys()
    def normalized(path):
        return path.read_bytes().replace(b"\r\n", b"\n")
    different = sorted(p for p in common if normalized(a[p]) != normalized(b[p]))
    gpu = [p for p in common if p.startswith("bsd/dev/lmi/adreno650/")]
    return {"common_paths": len(common), "same_after_eol": len(common) - len(different),
            "changed": different, "lmi_only": sorted(a.keys() - b.keys()),
            "cas_only": sorted(b.keys() - a.keys()), "gpu_shared_paths": len(gpu),
            "gpu_same_after_eol": len(set(gpu) - set(different))}


def sources(umi, lmi, cas, darwin):
    device = umi / "devices/xiaomi-mi-10"
    def read(p):
        return p.read_text(encoding="utf-8")
    u_loader = read(device / "loader/loader.c")
    d_loader = read(darwin / "arch/arm64/boot/src/xnu.h")
    u_touch = read(device / "overlays/xnu/files/bsd/dev/umi_touch.c")
    c_touch = read(cas / "kernel/bsd/dev/lmi/lmi_fts_probe.c")
    pins = [(f"TOUCH_GPIO_{pin}", f"LMI_GPIO_{pin}") for pin in ("SDA", "SCL", "RESET", "IRQ", "POWER")]
    pairs = pins + [("TOUCH_MAX_X", "LMI_FTS_PANEL_MAX_X"), ("TOUCH_MAX_Y", "LMI_FTS_PANEL_MAX_Y"),
                    ("UMI_FTS_ADDR", "LMI_FTS_I2C_ADDR"), ("UMI_FTS_FIFO", "LMI_FTS_CMD_FIFO"),
                    ("TOUCH_MAX", "LMI_FTS_TOUCH_ID_MAX")]
    touch = {a: [constant(u_touch, a), constant(c_touch, b)] for a, b in pairs}
    menu = read(device / "experimental/native-usb/patches/ufs-disk-menu-root-blocks.patch")
    flash = read(device / "loader/flashboot.c")
    ufs = read(darwin / "drivers/storage/ufs.c")
    slot = constant(flash, "FB_AREA_FIRST")
    state = slot + constant(flash, "FB_SLOT_BLOCKS") * constant(flash, "FB_SLOTS")
    return {
        "kernel_diff": compare_kernel(lmi, cas),
        "umi_boot_args": boot_layout(u_loader),
        "darwin_boot_args": boot_layout(d_loader),
        "touch_umi_then_cas": touch,
        "touch_differences": [name for name, (a, b) in touch.items() if a != b],
        "umi_menu_min_max_blocks": [constant(menu, "DISK_ROOT_MIN_BLOCKS"), constant(menu, "DISK_ROOT_MAX_BLOCKS")],
        "umi_slots_first_block": slot,
        "umi_state_block": state,
        "darwin_var_first_block": constant(ufs, "UFS_VAR_FIRST"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    size = modes.add_parser("size", help="independent upper bounds, never a flash verdict")
    size.add_argument("bytes", type=int, help="size in bytes of a raw APFS system container")
    src = modes.add_parser("sources", help="read the four source directories in docs/porting.md")
    for name in ("umi", "lmi", "cas", "darwin"):
        src.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        result = assess(args.bytes) if args.mode == "size" else sources(args.umi, args.lmi, args.cas, args.darwin)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(f"Check inputs and source revisions ({exc})")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
