"""Exercise M7 under local AArch64 EDK2 with a read-only temporary FAT drive."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .build_loader import ROOT, pinned
else:
    from build_loader import ROOT, pinned


def verify(output, expected, inside):
    if re.findall(rb"M7-IMAGE=([^\r\n]*)", output) != [b"inside" if inside else b"outside"]:
        raise ValueError("firmware relocated the test image or omitted its location")
    matches = re.findall(rb"UMI26-M7=([^\r\n]*)", output)
    if matches != [str(expected).encode()]:
        raise ValueError(f"expected exactly one M7 result with status {expected}")


def probe(umi, firmware, qemu, exchange=False, heartbeat=False, mmu=False):
    heartbeat = heartbeat or mmu
    paired = exchange or heartbeat
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "efi.h").write_bytes(pinned(umi / "devices/xiaomi-mi-10/loader/efi.h"))
        (folder / "fat/EFI/BOOT").mkdir(parents=True)
        source = "umi26_efi_exchange.c" if paired else "umi26_efi_memory.c"
        compiler = ["clang", "--target=aarch64-unknown-windows", "-ffreestanding",
                        "-fshort-wchar", "-mgeneral-regs-only", "-O1", "-Wall", "-Wextra",
                        *(["-DUMI26_HEARTBEAT"] if heartbeat else []),
                        *(["-DUMI26_MMU_TEST"] if mmu else []),
                        "-Werror", "-Wno-unused-function", "-I", ".", "-I", ROOT / "loader",
                        "-I", ROOT / "kernel", "-c", ROOT / "tests" / source, "-o", "mem.obj"]
        subprocess.run(compiler, cwd=tmp, check=True)
        cases = [("6G", 0xa1000000, 0), ("2G", 0xa1000000, 2), ("6G", 0x140000000, 2)]
        if mmu:
            cases.append(("6G", 0xa1000000, 15))
        for size, base, expected in cases:
            if expected == 15:
                subprocess.run([*compiler, "-DUMI26_TEST_MISSING_ALIAS"], cwd=tmp, check=True)
            subprocess.run(["lld-link", "/nodefaultlib", "/entry:efi_main",
                            "/subsystem:efi_application", f"/base:{base:#x}", "/timestamp:0",
                            "/out:fat/EFI/BOOT/BOOTAA64.EFI", "mem.obj"], cwd=tmp, check=True)
            run = subprocess.run([qemu, "-nodefaults", "-machine", "virt,gic-version=3",
                                  *(["-smp", "8,clusters=8,cores=1,threads=1"] if paired else []),
                                  "-cpu", "cortex-a76", "-accel", "tcg", "-m", size,
                                  "-display", "none", "-nic", "none", "-monitor", "none",
                                  "-serial", "stdio", "-bios", firmware.resolve(),
                                  "-drive", "if=none,format=raw,file=fat:ro:fat,readonly=on,id=esp",
                                  "-device", "virtio-blk-pci,drive=esp", "-no-reboot"],
                                 cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 check=True, timeout=45)
            if paired:
                name = "M10" if mmu else "M9" if heartbeat else "M8"
                frames = re.findall(b"UMI26-" + name.encode() + rb"=([^\r\n]*)", run.stdout)
                success = b"00-5" if heartbeat else b"00-3"
                if frames != ([success] if expected == 0 else [f"{expected:02d}-0".encode()]):
                    raise ValueError(f"unexpected {name} results: {frames}")
            else:
                verify(run.stdout, expected, base == 0x140000000)
            print(f"PASS QEMU EDK2 {size}, EFI base {base:#x}, " +
                  (f"{name} {frames[0].decode()}" if paired else f"M7 status {expected}"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--umi", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True, help="local AArch64 QEMU_EFI.fd")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--exchange", action="store_true", help="run M8 with CPU 0 and CPU 7")
    profile.add_argument("--heartbeat", action="store_true", help="M9 independent ARM64 program")
    profile.add_argument("--mmu-test", action="store_true", help="M10 translated ARM64 program")
    opts = parser.parse_args()
    probe(opts.umi, opts.firmware, opts.qemu, opts.exchange, opts.heartbeat, opts.mmu_test)
