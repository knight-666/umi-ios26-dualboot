"""Execute only the first CPU prologue of the local UMI test kernel in Unicorn."""
import argparse
from pathlib import Path
import struct
import subprocess

if __package__:
    from .ram_executable import BASE, inspect
else:
    from ram_executable import BASE, inspect


def probe(path, nm, size):
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC
    from unicorn import arm64_const as arm
    data = path.read_bytes()
    names = {"__start", "_start_first_cpu", "_intstack_top", "_bootstrap_pagetables"}
    symbols = {}
    for line in subprocess.check_output([nm, path], text=True).splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[-1] in names:
            symbols[fields[-1]] = int(fields[0], 16)
    if set(symbols) != names:
        raise ValueError("unexpected startup symbols")
    pc, target = inspect(data, symbols)
    phys = 0x100000000
    args = phys + 0x4000000 - 0x4000
    machine = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    # Only code pages and a synthetic argument page. No MMIO or system image.
    offset = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, n = struct.unpack_from("<II", data, offset)
        if cmd == 0x19:
            _, va, span, fileoff, length, _, prot = struct.unpack_from("<16s4QII", data, offset + 8)
            if span and va + span - BASE > args - phys:
                raise ValueError("kernel crosses the synthetic argument page")
            if span and prot == 5:
                address = va - BASE + phys
                machine.mem_map(address, span, UC_PROT_EXEC | UC_PROT_READ)
                machine.mem_write(address, data[fileoff:fileoff + length])
        offset += n
    page = bytearray(0x4000)
    struct.pack_into("<HHIQQQQ", page, 0, 2, 2, 0, BASE, phys, size, args + len(page))
    struct.pack_into("<QQ", page, 0x470, 0, size)
    machine.mem_map(args, len(page), UC_PROT_READ)
    machine.mem_write(args, bytes(page))
    machine.reg_write(arm.UC_ARM64_REG_X0, args)
    stop = target - BASE + phys + 0x68
    machine.emu_start(pc - BASE + phys, stop, count=27)
    checks = {
        "PC": stop, "X20": args, "X22": BASE, "X23": phys, "X24": size,
        "X25": symbols["_bootstrap_pagetables"] - BASE + phys, "X26": 0,
        "SP": symbols["_intstack_top"],
    }
    for name, wanted in checks.items():
        actual = machine.reg_read(getattr(arm, "UC_ARM64_REG_" + name))
        if actual != wanted:
            raise ValueError(f"{name}: got {actual:#x}, expected {wanted:#x}")
    print(f"{path.name} ({size >> 20} MiB): first branch, boot fields, page-table address "
          "and stack OK. Stopped before MMU switch.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--nm", default="llvm-nm")
    args = parser.parse_args()
    for name in ("direct.macho", "combined.macho"):
        for size in (0x80000000, (6336 - 1) << 20):  # ZH-04 span minus the loader log
            probe(args.directory / name, args.nm, size)
