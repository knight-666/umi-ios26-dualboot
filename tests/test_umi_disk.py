import ctypes
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import unicorn as uc
    from unicorn import arm64_const as reg
except ImportError:
    uc = None

SOURCE = Path(__file__).with_name("umi26_disk.c")
BLOCK = 4096
SIZE = 16 * BLOCK
GUARD = 64
EMPTY = b"\xA5" * (SIZE + 2 * GUARD)
DISK = b"".join(i.to_bytes(4, "little") + bytes((i * 71 + j) % 256 for j in range(BLOCK - 4))
                for i in range(16))


def cases():
    # All 136 complete intervals, including all three 16 KiB boundaries.
    for first in range(16):
        for count in range(1, 17 - first):
            yield SIZE, 1, first, count, count * BLOCK, True
    for size, op, first, count, capacity in (
        (SIZE - 1, 1, 0, 1, BLOCK), (SIZE + 1, 1, 0, 1, BLOCK),
        (SIZE, 2, 0, 1, BLOCK), (SIZE, 0, 0, 1, BLOCK),
        (SIZE, 1, 0, 0, SIZE), (SIZE, 1, 16, 1, BLOCK),
        (SIZE, 1, 15, 2, SIZE), (SIZE, 1, 3, 2, 2 * BLOCK - 1),
        (SIZE, 1, 2**64 - 1, 1, SIZE), (SIZE, 1, 1, 2**64 - 1, SIZE),
        (SIZE, 1, 0, 2**52, SIZE),
    ):
        yield size, op, first, count, capacity, False


def exercise(test, disk, dest, write, read, call):
    write(disk, DISK)
    out = dest + GUARD
    for size, op, first, count, capacity, valid in cases():
        with test.subTest(first=first, count=count, op=op, size=size, capacity=capacity):
            write(dest, EMPTY)
            test.assertEqual(call(disk, size, op, first, count, out, capacity), int(valid))
            body = DISK[first * BLOCK:(first + count) * BLOCK] if valid else b""
            test.assertEqual(read(dest, len(EMPTY)), EMPTY[:GUARD] + body + EMPTY[GUARD + len(body):])
            test.assertEqual(read(disk, SIZE), DISK)
    write(dest, EMPTY)
    for src, dst in ((disk, disk), (disk, disk + SIZE - 1), (disk, 0), (0, out),
                     (disk, 2**64 - 1), (2**64 - 1, out)):
        test.assertEqual(call(src, SIZE, 1, 0, 1, dst, BLOCK), 0)
        test.assertEqual(read(dest, len(EMPTY)), EMPTY)
        test.assertEqual(read(disk, SIZE), DISK)


@unittest.skipUnless(shutil.which("clang"), "requires clang")
class SyntheticDisk(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux host library")
    def test_native(self):
        with tempfile.TemporaryDirectory() as folder:
            lib = Path(folder) / "disk.so"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-shared",
                            "-fPIC", SOURCE, "-o", lib], check=True)
            call = ctypes.CDLL(str(lib)).transfer
            call.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint, ctypes.c_uint64,
                             ctypes.c_uint64, ctypes.c_void_p, ctypes.c_uint64]
            disk = ctypes.create_string_buffer(SIZE)
            dst = ctypes.create_string_buffer(len(EMPTY))
            exercise(self, ctypes.addressof(disk), ctypes.addressof(dst),
                     lambda a, b: ctypes.memmove(a, b, len(b)), ctypes.string_at, call)

    @unittest.skipUnless(uc and shutil.which("ld.lld"), "requires Unicorn and LLD")
    def test_arm64(self):
        code, disk, dest, stop = 0x10000, 0x40000, 0x80000, 0x1F000
        cpu = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_ARM)
        with tempfile.TemporaryDirectory() as folder:
            obj = Path(folder) / "disk.o"
            binary = Path(folder) / "disk.bin"
            subprocess.run(["clang", "--target=aarch64-none-elf", "-ffreestanding", "-O2",
                            "-mgeneral-regs-only", "-c", SOURCE, "-o", obj], check=True)
            subprocess.run(["ld.lld", "-Ttext=0x10000", "--oformat=binary", "-e", "transfer",
                            obj, "-o", binary], check=True)
            cpu.mem_map(code, 65536, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
            cpu.mem_write(code, binary.read_bytes())
        cpu.mem_map(disk, SIZE, uc.UC_PROT_READ)
        cpu.mem_map(dest, SIZE + BLOCK, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
        cpu.mem_map(0xA0000, 16384, uc.UC_PROT_READ | uc.UC_PROT_WRITE)

        def call(*args):
            for i, value in enumerate(args):
                cpu.reg_write(reg.UC_ARM64_REG_X0 + i, value)
            cpu.reg_write(reg.UC_ARM64_REG_SP, 0xA4000)
            cpu.reg_write(reg.UC_ARM64_REG_LR, stop)
            cpu.emu_start(code, stop, count=500000)
            self.assertEqual(cpu.reg_read(reg.UC_ARM64_REG_PC), stop)
            return cpu.reg_read(reg.UC_ARM64_REG_X0)

        exercise(self, disk, dest, cpu.mem_write, cpu.mem_read, call)
