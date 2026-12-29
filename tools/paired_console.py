"""Read only the QEMU supervisor's framed X7 replies over a local pipe."""
import json
from pathlib import Path
import re
import select
import subprocess
import tempfile
import time


def save(records):
    folder = Path(__file__).resolve().parents[1] / "local"
    folder.mkdir(exist_ok=True)
    dest = folder / f"qemu-x7-{time.time_ns()}.json"
    with dest.open("x", encoding="utf-8") as stream:
        json.dump({"source": "QEMU virt PL011", "phone": False, "cases": records}, stream, indent=2)
        stream.write("\n")
    print(f"Saved local/{dest.name}")


def assemble(address):
    kernel = Path(__file__).resolve().parents[1] / "kernel"
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        common = ["clang", "--target=aarch64-none-elf", "-DUMI26_QEMU_PROGRESS",
                  "-ffreestanding", "-mgeneral-regs-only", "-O2", "-Wall", "-Werror", "-c"]
        subprocess.run([*common, "-x", "assembler-with-cpp", kernel / "umi26_supervisor.inc",
                        "-o", "watch.o"], cwd=tmp, check=True)
        subprocess.run([*common, kernel / "umi26_qemu_uart.c", "-o", "uart.o"], cwd=tmp, check=True)
        (directory / "layout.ld").write_text(
            f"SECTIONS {{ . = {address:#x}; " +
            ".text : { watch.o(.text) *(.text*) } .rodata : { *(.rodata*) } "
            ".data : { *(.data*) } .bss : { *(.bss*) } "
            f'ASSERT(. < {address + 0x8000:#x}, "stack overlap") }}')
        subprocess.run(["ld.lld", "--oformat=binary", "-T", "layout.ld", "watch.o", "uart.o",
                        "-o", "watch.bin"], cwd=tmp, check=True)
        image = (directory / "watch.bin").read_bytes()
        if not 0x270 < len(image) <= 0x8000 or image[0x240:0x270] != bytes(48):
            raise ValueError("unexpected supervisor layout")
        return image


def parse(line):
    m = re.fullmatch(rb"OKAYX7-([0-7])-([0-4])-([01])-([01])\n", line)
    if not m:
        raise ValueError("malformed supervisor reply")
    status, stage, arrived, online = map(int, m.groups())
    if not status and (stage, arrived) != (4, 1):
        raise ValueError("incomplete supervisor success")
    return status, stage, arrived, online


def exchange(proc, request, deadline):
    proc.stdin.write(request + b"\n")
    line = bytearray()
    while len(line) < 64:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
            raise TimeoutError("QEMU serial response timed out")
        byte = proc.stdout.read(1)
        if not byte:
            raise EOFError("QEMU serial disconnected")
        line.extend(byte)
        if byte == b"\n":
            return bytes(line)
    raise ValueError("oversized serial reply")


def receive(args, ram, entry, *, pause=False):
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "kernel").write_bytes(ram)
        (Path(tmp) / "entry").write_bytes(entry)
        with subprocess.Popen([*args, "-monitor", "none", "-serial", "stdio"], cwd=tmp,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
            try:
                end = time.monotonic() + 6
                if exchange(proc, b"getvar:all", end) != b"FAILread only\n":
                    raise ValueError("unexpected response to unsupported command")
                if pause:
                    # Leave a partial request outstanding past the guest deadline.
                    proc.stdin.write(b"getvar:umi26-")
                    time.sleep(1.4)
                    return parse(exchange(proc, b"progress", end)), set()
                pending = set()
                previous = (0, 0, 0)
                while True:
                    report = parse(exchange(proc, b"getvar:umi26-progress", end))
                    if any(a < b for a, b in zip(report[1:], previous)):
                        raise ValueError("regressing supervisor report")
                    if report[0] != 7:
                        return report, pending
                    previous = report[1:]
                    pending.add(report[1:3])
                    time.sleep(.025)
            finally:
                proc.kill()
