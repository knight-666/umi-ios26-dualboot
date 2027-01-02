"""Offline compatibility test of the local legacy UMI registration pair.

Only the pinned development build is accepted. Run its own startup entry
and registrar in disposable CPU memory. Never run a policy callback, call
a provider in the target XNU, or write a kernel file.
"""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess

PIN = "be4395415dc75b6e6372ebd1229ed5b00521ffdca68a8dd89ef0110171762198"
ENTRY = "___startup_EARLY_BOOT_entry_miniamfi_init_264"
INIT = "_miniamfi_init"
REG = "_amfi_interface_register"
TABLE = "_miniamfi"
CHECK = "_mini_tc_checkRuntimeForUUID"
NEEDED = {ENTRY, INIT, REG, TABLE, CHECK, "_amfi", "_img4if", "_panic"}
BASE = 0xfffffff000000000
PAGE = 4096


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load(path, nm):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == 22426040,
            "expected the pinned development kernel")
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == PIN, "different reference build")
    require(struct.unpack_from("<4I", data) == (0xfeedfacf, 0x100000c, 0, 2),
            "unexpected ARM64 file")
    syms = {}
    for row in subprocess.check_output([nm, path.resolve()], text=True).splitlines():
        fields = row.split()
        if len(fields) == 3 and fields[2] in NEEDED:
            address, name = int(fields[0], 16), fields[2]
            require(name not in syms and BASE < address < BASE + 2**32, "ambiguous symbol")
            syms[name] = address
    require(syms.keys() == NEEDED, "missing registration symbols")
    segments = {}
    pos = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, size = struct.unpack_from("<II", data, pos)
        if cmd == 25:
            name, va, span, offset, count = struct.unpack_from("<16s4Q", data, pos + 8)
            require(count <= span and offset + count <= len(data), "invalid reference segment")
            segments[name.rstrip(b"\0")] = (va, offset, count)
        pos += size

    def read(segment, address, length):
        va, offset, count = segments[segment]
        index = address - va
        require(0 <= index <= count - length, "symbol outside reference segment")
        return data[offset + index:offset + index + length]

    entry = read(b"__BOOTDATA", syms[ENTRY], 24)
    require(struct.unpack("<3Q", entry) == (16, syms[INIT], 0), "unexpected startup registration")
    table = read(b"__DATA_CONST", syms[TABLE], 472)
    check_legacy_layout(table, syms[CHECK])
    pages = {}
    for name, segment in ((INIT, b"__TEXT_EXEC"), (REG, b"__TEXT_EXEC"),
                          ("_amfi", b"__DATA_CONST"), ("_img4if", b"__DATA_CONST"),
                          (TABLE, b"__DATA_CONST")):
        base = syms[name] & -PAGE
        pages[base - BASE] = read(segment, base, PAGE)
    return {k: v - BASE for k, v in syms.items()}, pages


def check_legacy_layout(table, expected_check):
    require(len(table) == 472 and struct.unpack_from("<I", table, 280)[0] == 3,
            "not the expected legacy TrustCache interface")
    old, current = struct.unpack_from("<QQ", table, 280 + 88)
    require(expected_check != 0 and old == expected_check and current != expected_check,
            "ambiguous TrustCache UUID check slot")


def observe(syms, pages):
    from unicorn import (Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                         UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC)
    from unicorn.arm64_const import (UC_ARM64_REG_LR, UC_ARM64_REG_PC,
                                     UC_ARM64_REG_SP, UC_ARM64_REG_X0)
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    # A common address translation preserves PC-relative page distances.
    # Map no other kernel segments and never enter the functions in the table.
    for addr, data in pages.items():
        code = any(addr <= syms[k] < addr + PAGE for k in (INIT, REG))
        cpu.mem_map(addr, PAGE, UC_PROT_READ | (UC_PROT_EXEC if code else UC_PROT_WRITE))
        cpu.mem_write(addr, data)
    stack, stop = 0x30000000, 0x31000000
    cpu.mem_map(stack, PAGE, UC_PROT_READ | UC_PROT_WRITE)
    cpu.reg_write(UC_ARM64_REG_SP, stack + PAGE)
    cpu.reg_write(UC_ARM64_REG_LR, stop)

    def slot(name):
        return int.from_bytes(cpu.mem_read(syms[name], 8), "little")

    calls, stores = [], []

    def before(machine, pc, size, _):
        require(size == 4 and (syms[INIT] <= pc < syms[INIT] + 12 or
                               syms[REG] <= pc < syms[INIT]), "unexpected entry outside registrar")
        if pc == syms[REG]:
            require(machine.reg_read(UC_ARM64_REG_X0) == syms[TABLE], "wrong argument")
            calls.append(pc)

    def write(machine, access, addr, size, value, _):
        if stack <= addr <= stack + PAGE - size:
            return
        require((addr, size, value) == (syms["_amfi"], 8, syms[TABLE]), "unexpected store")
        stores.append(addr)

    cpu.hook_add(UC_HOOK_CODE, before)
    cpu.hook_add(UC_HOOK_MEM_WRITE, write)
    require(not slot("_amfi") and not slot("_img4if"), "slots must start empty")
    cpu.emu_start(syms[INIT], stop, count=32)
    require(cpu.reg_read(UC_ARM64_REG_PC) == stop and slot("_amfi") == syms[TABLE] and
            len(calls) == len(stores) == 1 and not slot("_img4if"), "registration not witnessed")
    # The existing registration must survive a second attempt. Stop on the
    # branch destination, before the first panic instruction.
    cpu.emu_start(syms[INIT], syms["_panic"], count=32)
    require(cpu.reg_read(UC_ARM64_REG_PC) == syms["_panic"] and len(calls) == 2 and
            len(stores) == 1 and slot("_amfi") == syms[TABLE] and not slot("_img4if"),
            "duplicate registration was not rejected")
    return "Legacy AMFI registered once. Duplicate stopped at panic. Image4 remains absent."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--nm", default="llvm-nm")
    args = parser.parse_args()
    print(observe(*load(args.reference, args.nm)))
    print("BLOCKED: legacy TrustCache v3 / AMFI table 472 bytes, target v4 / 528 bytes.")
    raise SystemExit(3)
