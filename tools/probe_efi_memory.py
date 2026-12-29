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


def probe(umi, firmware, qemu, exchange=False):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "efi.h").write_bytes(pinned(umi / "devices/xiaomi-mi-10/loader/efi.h"))
        (folder / "fat/EFI/BOOT").mkdir(parents=True)
        source = "umi26_efi_exchange.c" if exchange else "umi26_efi_memory.c"
        subprocess.run(["clang", "--target=aarch64-unknown-windows", "-ffreestanding",
                        "-fshort-wchar", "-mgeneral-regs-only", "-O1", "-Wall", "-Wextra",
                        "-Werror", "-Wno-unused-function", "-I", ".", "-I", ROOT / "loader",
                        "-I", ROOT / "kernel", "-c", ROOT / "tests" / source, "-o", "mem.obj"],
                       cwd=tmp, check=True)
        for size, base, expected in (("6G", 0xa1000000, 0), ("2G", 0xa1000000, 2),
                                     ("6G", 0x140000000, 2)):
            subprocess.run(["lld-link", "/nodefaultlib", "/entry:efi_main",
                            "/subsystem:efi_application", f"/base:{base:#x}", "/timestamp:0",
                            "/out:fat/EFI/BOOT/BOOTAA64.EFI", "mem.obj"], cwd=tmp, check=True)
            run = subprocess.run([qemu, "-nodefaults", "-machine", "virt,gic-version=3",
                                  *(["-smp", "8,clusters=8,cores=1,threads=1"] if exchange else []),
                                  "-cpu", "cortex-a76", "-accel", "tcg", "-m", size,
                                  "-display", "none", "-nic", "none", "-monitor", "none",
                                  "-serial", "stdio", "-bios", firmware.resolve(),
                                  "-drive", "if=none,format=raw,file=fat:ro:fat,readonly=on,id=esp",
                                  "-device", "virtio-blk-pci,drive=esp", "-no-reboot"],
                                 cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 check=True, timeout=45)
            if exchange:
                frames = re.findall(rb"UMI26-M8=([^\r\n]*)", run.stdout)
                if frames != ([b"00-3"] if expected == 0 else [b"02-0"]):
                    raise ValueError(f"unexpected M8 results: {frames}")
            else:
                verify(run.stdout, expected, base == 0x140000000)
            print(f"PASS QEMU EDK2 {size}, EFI base {base:#x}, " +
                  (f"M8 {frames[0].decode()}" if exchange else f"M7 status {expected}"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--umi", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True, help="local AArch64 QEMU_EFI.fd")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    parser.add_argument("--exchange", action="store_true", help="run M8 with CPU 0 and CPU 7")
    opts = parser.parse_args()
    probe(opts.umi, opts.firmware, opts.qemu, opts.exchange)
