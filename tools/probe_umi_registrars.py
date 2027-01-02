"""Unit-test the real UMI receiver objects in isolated ARM64 CPU memory.

No kernel is booted. The three opaque test identities point to unmapped
memory. No service table, verification routine, or policy is supplied.
"""
import argparse
import hashlib
from itertools import permutations
from pathlib import Path
import struct
import subprocess
import tempfile

if __package__:
    from .build_xnu_probe import ROOT, compile_component
    from .trust_arch import require, select
else:
    from build_xnu_probe import ROOT, compile_component
    from trust_arch import require, select

PINS = {
    "interface.o": "9e6695bc4d2a74f8d636b10cacdd5ea8bb4c649c0e4e4e3724f8e62f826954e9",
    "amfi.o": "355e04a0d032db6708bc990690c258a4531a992be946b3d4a2b9466b30c187da",
}
# Test caller, XNU receiver, slot.
PAIRS = (
    ("_test_image", "_img4_interface_register", "_img4if"),
    ("_test_integrity", "_amfi_interface_register", "_amfi"),
    ("_test_entitlements", "_amfi_core_entitlements_register", "_libCoreEntitlements"),
)
BASE, PAGE = 1 << 32, 16384
STACK, STOP = 0x20000000, 0x21000000


def build(tree, ld, tmp):
    source = tmp / "umi_registrar.c"
    source.write_bytes((ROOT / "tests" / source.name).read_bytes())
    (tmp / "umi26_trust_abi.h").write_bytes((ROOT / "kernel/umi26_trust_abi.h").read_bytes())
    compile_component(tmp, source, tree, tmp, "kern_trustcache")
    obj = tree / "BUILD/obj/RELEASE_ARM64_UMI/libkern/RELEASE"
    for name, digest in PINS.items():
        data = (obj / name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, "unreviewed UMI receiver build")
        require(select(data)[1]["container"] == "thin", "expected thin UMI object")
        (tmp / name).write_bytes(data)
    require(select((tmp / "umi_registrar.o").read_bytes())[1]["minimum_ios"] == "26.0.0",
            "unexpected test caller target")
    # The only external dependency is the panic destination. Stop before
    # its first instruction. A trap also prevents a silent return.
    subprocess.run(["clang", "--target=arm64-apple-ios26.0", "-x", "assembler", "-c",
                    "-", "-o", "end.o"], cwd=tmp, check=True,
                   input=b".text\n.p2align 2\n.globl _panic\n_panic:\n brk #1\n")
    subprocess.run([ld, "-arch", "arm64", "-ios_version_min", "26.0", "-static",
                    "-e", "_test_image", "-o", "unit", "umi_registrar.o", *PINS, "end.o"],
                   check=True, cwd=tmp)
    return tmp / "unit"


def layout(data, lines):
    require(2*PAGE < len(data) <= 3*PAGE and
            struct.unpack_from("<4I", data) == (0xfeedfacf, 0x100000c, 0, 2), "unexpected test image")
    count, size = struct.unpack_from("<II", data, 16)
    require(0 < count <= 32 and size <= PAGE-32, "unexpected command count")
    pos, segments = 32, set()
    for _ in range(count):
        cmd, n = struct.unpack_from("<II", data, pos)
        require(n >= 8 and not n % 8 and pos+n <= size+32, "bad unit command")
        if cmd == 25:
            require(n >= 72, "short segment")
            name, va, span, off, length, maximum, prot = struct.unpack_from("<16s4QII", data, pos+8)
            name = name.rstrip(b"\0")
            require(name not in segments and name in (b"__PAGEZERO", b"__TEXT", b"__DATA", b"__LINKEDIT"),
                    "unexpected segment")
            segments.add(name)
            if name in (b"__TEXT", b"__DATA"):
                offset, access = (0, 5) if name == b"__TEXT" else (PAGE, 3)
                require((va, span, off, length, maximum, prot) ==
                        (BASE+offset, PAGE, offset, PAGE, access, access), "unexpected unit page")
        pos += n
    require(pos == size+32 and len(segments) == 4, "missing unit segment")
    slots = {slot for _, _, slot in PAIRS}
    names = {s for row in PAIRS for s in row} | {"_panic"}
    syms = {}
    for line in lines:
        fields = line.split()
        if not fields or fields[-1] == "__mh_execute_header":
            continue
        require(len(fields) == 3, "unexpected symbol record")
        addr, kind, name = fields
        value = int(addr, 16)
        require(name in names and name not in syms and value not in syms.values(), "unexpected unit symbol")
        if name in slots:
            require(kind == "S" and BASE+PAGE <= value <= BASE+2*PAGE-8 and value%8 == 0,
                    "misplaced unit slot")
        else:
            require(kind == "T" and BASE+size+32 <= value < BASE+PAGE and value%4 == 0,
                    "misplaced unit function")
        syms[name] = value
    require(syms.keys() == names, "missing registration symbols")
    return syms


def exercise(data, syms, order, duplicate):
    from unicorn import (Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                         UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC)
    from unicorn.arm64_const import UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.mem_map(BASE, PAGE, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_map(BASE+PAGE, PAGE, UC_PROT_READ | UC_PROT_WRITE)
    cpu.mem_map(STACK, PAGE, UC_PROT_READ | UC_PROT_WRITE)
    cpu.mem_write(BASE, data[:2*PAGE])
    calls, stores = [], []
    entries = {syms[receiver] for _, receiver, _ in PAIRS}

    def step(machine, pc, size, _):
        require(size == 4 and (pc == start or receiver <= pc < receiver+60), "unexpected control flow")
        if pc in entries:
            calls.append((pc, machine.reg_read(UC_ARM64_REG_X0)))

    def write(machine, _, address, size, value, context):
        if STACK <= address and address+size <= STACK+PAGE:
            return
        stores.append((address, size, value))

    cpu.hook_add(UC_HOOK_CODE, step)
    cpu.hook_add(UC_HOOK_MEM_WRITE, write)
    expected = bytearray(data[PAGE:PAGE*2])
    require(not any(expected), "initial slots must be empty")
    for index, service in enumerate((*order, duplicate)):
        caller, target, slot = PAIRS[service]
        start, receiver, dest = syms[caller], syms[target], syms[slot]
        tag = 0x40000000 + index*PAGE  # Intentionally unmapped in this isolated unit.
        end = STOP if index < 3 else syms["_panic"]
        cpu.reg_write(UC_ARM64_REG_SP, STACK+PAGE)
        cpu.reg_write(UC_ARM64_REG_LR, STOP)
        cpu.reg_write(UC_ARM64_REG_X0, tag)
        calls.clear()
        stores.clear()
        cpu.emu_start(start, end, count=32)
        require(cpu.reg_read(UC_ARM64_REG_PC) == end and calls == [(receiver, tag)],
                "unexpected receiver or exit")
        require(stores == ([(dest, 8, tag)] if index < 3 else []), "unexpected slot write")
        if index < 3:
            struct.pack_into("<Q", expected, dest-BASE-PAGE, tag)
        require(cpu.mem_read(BASE+PAGE, PAGE) == expected, "registration affected another slot")


def run(tree, ld, nm):
    with tempfile.TemporaryDirectory() as where:
        path = build(tree.resolve(), ld, Path(where))
        data = path.read_bytes()
        syms = layout(data, subprocess.check_output([nm, path], text=True).splitlines())
    for order in permutations(range(3)):
        for duplicate in range(3):
            exercise(data, syms, order, duplicate)
    print("18 isolated cases: 54 single-slot writes, 18 duplicates stopped at panic.")
    print("BLOCKED: receiver unit only. No provider, policy, verification or kernel boot.")
    return 3


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--ld", required=True)
    parser.add_argument("--nm", default="llvm-nm")
    args = parser.parse_args()
    raise SystemExit(run(args.tree, args.ld, args.nm))
