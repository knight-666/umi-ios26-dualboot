"""Run only the local, standalone ARM64 UMI component test in Unicorn."""
import argparse
from pathlib import Path
import struct

BINARY = Path(__file__).resolve().parents[1] / "out/xnu26-probe/umi26-test.macho"
# Test numbers correspond to tests/xnu26/fixture.c. Return values are from
# kernel/umi26_early.h. Reset the CPU and all kernel globals between cases.
CASES = (
    ("umi", 0), ("padded stride", 0), ("wrong ABI", 1),
    ("old board key only", 2), ("conflicting board names", 2),
    ("wrong PSCI", 3), ("inconsistent RAM window", 4), ("short stride", 5),
    ("wrong CPU count", 6), ("missing RAM size", 4),
    ("unterminated arguments", 1), ("screen crosses reservation", 5),
    ("missing CPU arguments", 6),
    ("wrong physical core", 6), ("second core in diagnostic mode", 6),
    ("wrong GIC redistributor", 7), ("zero timer frequency", 8),
    ("shifted I/O base", 7), ("different timer frequency", 8),
    ("physical DT address instead of virtual", 4), ("DT shifted by one page", 4),
    ("DT overlaps arguments", 4), ("misaligned first free byte", 4),
    ("misaligned RAM base", 4), ("misaligned RAM claim", 4),
    ("display region overlap", 4), ("payload region overlap", 4),
    ("RAM wraps at 64 bits", 4), ("RAM starts after payload", 0),
    ("RAM ends at display base", 0), ("shifted virtual base and DT", 4),
    ("partial DT word", 4), ("no space for DT", 4), ("empty DT", 1),
    ("DT at address limit", 4),
    ("old I/O window omits Kona GCC", 7), ("new I/O base with old GIC offsets", 7),
    ("RAM GIC only", 0), ("SDX55 metadata only", 0),
    ("unexpected SART", 9), ("unexpected UFS", 9), ("duplicate GIC", 9),
    ("modem with registers", 9), ("wrong exception level", 10),
    ("MMU off", 10), ("caches off", 10), ("wrong TG1", 10),
    ("TTBR1 walks off", 10), ("stale TTBR1", 10), ("unaligned root", 10),
    ("zero root", 10), ("SART at root", 9),
    ("ZH-04 core 0 supervises core 7, 6336 MiB span", 0),
    ("core 0 cannot supervise itself", 11), ("core 7 cannot supervise itself", 11),
    ("log reservation counted as usable", 4), ("unapproved extra boot option", 11),
)


def layout(data, data_region=b"__DATA"):
    magic, arch, _, kind, count, size = struct.unpack_from("<6I", data)
    if (magic, arch, kind) != (0xFEEDFACF, 0x0100000C, 2) or size + 32 > len(data):
        raise ValueError("expected a local ARM64 Mach-O executable")
    offset = 32
    regions = {}
    entry = None
    for _ in range(count):
        cmd, n = struct.unpack_from("<II", data, offset)
        if n < 8 or offset + n > size + 32:
            raise ValueError("invalid load command size")
        if cmd == 0x19:
            name, addr, span, start, length, _, prot = struct.unpack_from("<16s4QII", data, offset+8)
            name = name.rstrip(b"\0")
            if name in (b"__TEXT", b"__DATA_CONST", b"__DATA"):
                if (n < 72 or not 0 < span <= 0x100000 or length > span or start+length > len(data)
                        or addr % 4096 or prot != (5 if name == b"__TEXT" else 3)
                        or name in regions):
                    raise ValueError("unexpected test region")
                regions[name] = addr, (span + 4095) & ~4095, prot, data[start:start+length]
        elif cmd == 0x80000028:
            entry, = struct.unpack_from("<Q", data, offset + 8)
        offset += n
    if (offset != size + 32 or b"__TEXT" not in regions or data_region not in regions or
            entry is None or entry >= len(regions[b"__TEXT"][3]) or entry % 4):
        raise ValueError("missing test code, data or entry")
    return regions, regions[b"__TEXT"][0] + entry


def run(regions, entry, case, *args):
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_PROT_READ, UC_PROT_WRITE
    from unicorn.arm64_const import UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0
    from unicorn.arm64_const import UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for addr, size, prot, data in regions.values():
        cpu.mem_map(addr, size, prot)
        if data:
            cpu.mem_write(addr, data)
    stack, stop = 0x70000000, 0x71000000
    cpu.mem_map(stack, 0x10000, UC_PROT_READ | UC_PROT_WRITE)
    cpu.reg_write(UC_ARM64_REG_SP, stack + 0x10000)
    cpu.reg_write(UC_ARM64_REG_X0, case)
    if len(args) > 3:
        raise ValueError("at most four scalar arguments")
    for register, value in zip((UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3), args):
        cpu.reg_write(register, value)
    cpu.reg_write(UC_ARM64_REG_LR, stop)
    cpu.emu_start(entry, stop, count=500000)
    if cpu.reg_read(UC_ARM64_REG_PC) != stop:
        raise RuntimeError(f"case {case} did not return")
    return cpu.reg_read(UC_ARM64_REG_X0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel-headers", action="store_true", help="run the kernel-header variant")
    parser.add_argument("--common", action="store_true", help="use the HakiOS common board build")
    args = parser.parse_args()
    folder = BINARY.parent / "common" if args.common else BINARY.parent
    binary = (folder / "kernel-headers" if args.kernel_headers else folder) / BINARY.name
    regions, entry = layout(binary.read_bytes())
    for case, (name, expected) in enumerate(CASES):
        actual = run(regions, entry, case)
        if actual != expected:
            raise RuntimeError(f"{name}: expected {expected}, got {actual}")
        print(f"PASS: {name} => {actual}")
    print(f"ARM64: {len(CASES)} component tests passed (emulator, no hardware)")


if __name__ == "__main__":
    main()
