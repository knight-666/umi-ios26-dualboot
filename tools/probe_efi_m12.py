"""Run a local paired XNU from the real EFI allocation and polling path."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .build_loader import ROOT, pinned
    from .m12_image import stage
else:
    from build_loader import ROOT, pinned
    from m12_image import stage


def scheduler_record(output, expected):
    records = re.findall(rb"SCHED ([^\r\n]*)\r", output)
    if len(records) != 1 or not re.fullmatch(rb"[0-9A-F]{2}( [0-9A-F]{8}){3} [0-9A-F]{2}", records[0]):
        raise ValueError("invalid QEMU scheduler record")
    values = tuple(int(field, 16) for field in records[0].split())
    flags, interrupts, ticks, timers, entries = values
    if expected in (b"00-6-1", b"26-6-0"):
        if not interrupts or timers != interrupts:
            raise ValueError("inconsistent scheduler interrupt counts")
        if expected == b"00-6-1":
            if flags != 255 or entries != 1 or not 960000 <= ticks < 19200000:
                raise ValueError("incomplete worker wakeup")
        elif flags != 143 or entries or ticks:
            raise ValueError("did not observe the queued worker timing out")
    elif any(values):
        raise ValueError("worker data before CPU start")
    return values


def probe(umi, firmware, kernel, qemu, nm, quick=False, m13=False, m14=False, m15=False, m16=False):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "efi.h").write_bytes(pinned(umi / "devices/xiaomi-mi-10/loader/efi.h"))
        (folder / "fat/EFI/BOOT").mkdir(parents=True)
        stage(folder, kernel, nm, virtual=True, m13=m13, m14=m14, m15=m15, m16=m16)
        compiler = ["clang", "--target=aarch64-unknown-windows", "-ffreestanding", "-fshort-wchar",
                    "-mgeneral-regs-only", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                    "-I", ".", "-I", ROOT / "loader", "-I", ROOT / "kernel",
                    "-c", ROOT / "tests/umi26_efi_m12.c", "-o", "m12.obj"]
        cases = [("6G", 0xa1000000, b"00-4"), ("2G", 0xa1000000, b"02-0"),
                 ("6G", 0x140000000, b"02-0"), ("6G", 0xa1000000, b"20-0"),
                 ("6G", 0xa1000000, b"16-4")]
        if m13:
            compiler.append("-DUMI26_M13")
            # M13 has no hold flag. Inject after real CPU_OFF in the EFI harness.
            cases[-1:] = [("6G", 0xa1000000, b"21-4"), ("6G", 0xa1000000, b"17-4")]
        if m14:
            compiler.append("-DUMI26_M14")
            cases = [("6G", 0xa1000000, b"00-5-1"), ("6G", 0xa1000000, b"23-5-0"),
                     ("2G", 0xa1000000, b"02-0-0"), ("6G", 0x140000000, b"02-0-0"),
                     ("6G", 0xa1000000, b"20-0-0")]
        if m15:
            compiler.append("-DUMI26_M15")
            cases = [("6G", 0xa1000000, b"00-5-5"), ("6G", 0xa1000000, b"23-5-2"),
                     ("6G", 0xa1000000, b"25-5-2"), ("6G", 0xa1000000, b"25-5-5"),
                     ("2G", 0xa1000000, b"02-0-0"), ("6G", 0x140000000, b"02-0-0"),
                     ("6G", 0xa1000000, b"20-0-0")]
        if m16:
            compiler.append("-DUMI26_M16")
            cases = [("6G", 0xa1000000, b"00-6-1"), ("6G", 0xa1000000, b"26-6-0"),
                     ("2G", 0xa1000000, b"02-0-0"), ("6G", 0x140000000, b"02-0-0"),
                     ("6G", 0xa1000000, b"20-0-0")]
        profile = b"M16" if m16 else b"M15" if m15 else b"M14" if m14 else b"M13" if m13 else b"M12"
        for size, base, expected in cases[:1] if quick else cases:
            (folder / "seed.bin").write_bytes(os.urandom(256))
            flags = ["-DM12_NO_RNG"] if expected.startswith(b"20-0") else []
            if expected == b"26-6-0":
                flags.append("-DM16_LATE_CALL")
            if expected == b"23-5-2":
                flags.append("-DM15_MASK_THIRD")
            if expected == b"25-5-2":
                flags.append("-DM15_WITHHOLD_ACK")
            if expected == b"25-5-5":
                flags.append("-DM15_CORRUPT_RECORD")
            if expected == b"23-5-0":
                flags.append("-DM14_MASK_TIMER")
            if expected == b"16-4":
                flags.append("-DM12_SIMULATE_STALLED_EXIT")
            if expected == b"21-4":
                flags.append("-DM13_LOST_SAMPLE")
            if expected == b"17-4":
                flags.append("-DM13_UNKNOWN_AFFINITY")
            subprocess.run([*compiler, *flags], cwd=tmp, check=True)
            subprocess.run(["lld-link", "/nodefaultlib", "/entry:efi_main",
                            "/subsystem:efi_application", f"/base:{base:#x}", "/timestamp:0",
                            "/out:fat/EFI/BOOT/BOOTAA64.EFI", "m12.obj"], cwd=tmp, check=True)
            run = subprocess.run([qemu, "-nodefaults", "-machine", "virt,gic-version=3",
                                  "-smp", "8,clusters=8,cores=1,threads=1",
                                  "-cpu", "cortex-a76,cntfrq=19200000", "-accel", "tcg", "-m", size,
                                  "-display", "none", "-nic", "none", "-monitor", "none",
                                  "-serial", "stdio", "-bios", firmware.resolve(),
                                  "-drive", "if=none,format=raw,file=fat:ro:fat,readonly=on,id=esp",
                                  "-device", "virtio-blk-pci,drive=esp", "-no-reboot"],
                                 cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 check=True, timeout=100)
            frames = re.findall(b"UMI26-" + profile + rb"=([^\r\n]*)", run.stdout)
            if m13 and len(frames) == 1 and re.fullmatch(rb"\d\d-\d-[\dA-F]{2}", frames[0]):
                flags = int(frames[0][-2:], 16)
                if (expected == b"00-4" and flags & 0x11 == 0x11) or (expected != b"00-4" and not flags):
                    expected += frames[0][-3:]
            if m16:
                print("flags, IRQ delta, ticks, XNU timer delta, worker entries:",
                      *scheduler_record(run.stdout, expected), flush=True)
            if frames != [expected] or (m13 and len(expected) != 7):
                raise ValueError(f"unexpected {profile} results: {frames}, expected {expected}")
            print(f"PASS QEMU EDK2 {size}, EFI base {base:#x}, {profile.decode()} {expected.decode()}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--umi", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True)
    parser.add_argument("--kernel", type=Path, required=True, help="local --paired standalone .macho")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--quick", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--m16", action="store_true", help="XNU delayed worker and scheduler return")
    mode.add_argument("--m15", action="store_true", help="five IRQs with per-pulse acknowledgement")
    mode.add_argument("--m14", action="store_true", help="paired XNU one-shot IRQ test")
    mode.add_argument("--m13", action="store_true", help="paired XNU with read-only GIC check")
    opts = parser.parse_args()
    probe(opts.umi, opts.firmware, opts.kernel, opts.qemu, opts.nm, opts.quick, opts.m13, opts.m14, opts.m15, opts.m16)
