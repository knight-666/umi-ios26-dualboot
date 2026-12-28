"""Execute only the first CPU prologue of the local UMI test kernel in Unicorn."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess

if __package__:
    from .ram_executable import BASE, inspect
else:
    from ram_executable import BASE, inspect


def secondary_code(image):
    if hashlib.sha256(image).hexdigest() not in {
            "a2aa4bb00d76435dbda6bd4c89bf9eb3ed0d416b1dc8a45a34dd6f14a1528a30",
            "a5d98a9a88b9886f6d760885d8df7047d75684840ef3d752fa64820d4c7861ec"}:
        raise ValueError("review the secondary entry and offsets for this EFI revision")
    # From the linked PE disassembly, all offsets relative to a simulated load base.
    entry = 0x1240
    pe, = struct.unpack_from("<I", image, 60)
    header, = struct.unpack_from("<H", image, pe + 20)
    name, span, rva, _, raw = struct.unpack_from("<8s4I", image, pe + 24 + header)
    if name.rstrip(b"\0") != b".text" or not rva <= entry < rva + span - 84:
        raise ValueError("secondary entry outside EFI text")
    # Only the 21 instructions from other_cpu_entry to its indirect branch.
    start = raw + entry - rva
    return image[start:start + 84]


def secondary(machine, image, kernel_pc, args):
    """Emulate the unused kernel handoff in the exact EFI build tested on umi."""
    from unicorn import UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE
    from unicorn import arm64_const as arm
    base = 0x40000000
    entry, context, stage = base + 0x1240, base + 0x2c060, base + 0x2c200
    machine.mem_map(entry & ~4095, 4096, UC_PROT_READ | UC_PROT_EXEC)
    machine.mem_write(entry, secondary_code(image))
    machine.mem_map(context & ~4095, 4096, UC_PROT_READ | UC_PROT_WRITE)
    machine.mem_write(context + 24, struct.pack("<Q", 0x30d01805))
    machine.mem_write(context + 40, struct.pack("<Q", 0x300000))
    request = base + 0x30000
    machine.mem_map(request, 4096, UC_PROT_READ)
    machine.mem_write(request, struct.pack("<QQ", kernel_pc, args))
    machine.reg_write(arm.UC_ARM64_REG_X0, request)
    machine.emu_start(entry, kernel_pc, count=21)
    if (machine.reg_read(arm.UC_ARM64_REG_PC) != kernel_pc or
            machine.reg_read(arm.UC_ARM64_REG_X0) != args or
            machine.mem_read(stage, 8) != struct.pack("<Q", 1)):
        raise ValueError("secondary CPU failed to signal arrival and pass boot_args")


def probe(path, nm, size, loader=None):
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
    if loader:
        secondary(machine, loader.read_bytes(), pc - BASE + phys, args)
        print("EFI secondary entry: arrival flag, boot_args and branch OK (emulator)")
    else:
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
    parser.add_argument("--loader", type=Path, help="also emulate the pinned ZH-05 secondary entry")
    args = parser.parse_args()
    for name in ("direct.macho", "combined.macho"):
        for size in (0x80000000, (6336 - 1) << 20):  # ZH-04 span minus the loader log
            probe(args.directory / name, args.nm, size, args.loader)
