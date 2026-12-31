"""CPU-only UMI handoff in QEMU. Supply fixed bytes as a read-only register
fixture. This guest has no model of Qualcomm's interrupt delivery hardware."""
import argparse
from pathlib import Path
import struct
import subprocess
if __package__:
    from . import probe_m12_umi as previous, m12_image, probe_ram_mmu as mmu
else:
    import probe_m12_umi as previous, m12_image, probe_ram_mmu as mmu


def fixture(missing):
    data = bytearray(0x160000)
    struct.pack_into("<I", data, 0, 0x12)
    for index in range(8):
        affinity = index << 8
        if missing and index == 7:
            affinity = 0x800
        offset = 0x60000 + index * 0x20000
        struct.pack_into("<Q", data, offset + 8, (affinity << 32) | (16 if index == 7 else 0))
        struct.pack_into("<I", data, offset + 0x14, 0 if index == 7 else 6)
    return data


def check_no_gic(cpu, symbols, profile, sample):
    magic = {14: 0x2149523431494d55, 15: 0x2149523531494d55,
             16: 0x2143533631494d55, 17: 0x2143533731494d55,
             18: 0x2143533831494d55}[profile]
    mmu.require(sample == (magic, 22, 0, 0, 0, 0, 1, 0),
                f"expected unavailable GIC and unchanged timer, got {sample}")
    if profile in (17, 18):
        # Keep each memory read within a single GDB remote packet.
        base = symbols[f"_umi26_m{profile}_rounds"]
        for offset in range(0, m12_image.ROUNDS_BYTES, 1024):
            length = min(1024, m12_image.ROUNDS_BYTES - offset)
            mmu.require(cpu.read(base + offset, length) == bytes(length),
                        f"unexpected M{profile} worker activity")
    if profile == 15:
        mmu.require(cpu.read(symbols["_umi26_m15_pulses"], 768) == bytes(768),
                    "unexpected heartbeat activity")


def probe(kernel, loader, nm, qemu, missing=False, *, m14=False, m15=False, m16=False, m17=False, m18=False):
    timer = m14 or m15 or m16 or m17 or m18
    profile = 18 if m18 else 17 if m17 else 16 if m16 else 15 if m15 else 14 if m14 else 13
    prefix = f"_umi26_m{profile}_"
    modes = dict(m13=not timer, m14=m14, m15=m15, m16=m16, m17=m17, m18=m18)
    lines = subprocess.check_output([nm, kernel], text=True).splitlines()
    symbols = m12_image.collect_symbols(lines, False, **modes)
    needed = {name for name in previous.NEEDED if not name.startswith("_umi26_m12_")}
    for line in lines:
        fields = line.split()
        if len(fields) == 3 and fields[2] in needed:
            symbols[fields[2]] = int(fields[0], 16)
    mmu.require(needed <= symbols.keys(), "incomplete XNU symbols")
    ram, efi, switch = mmu.prepare(kernel.read_bytes(), symbols, m12_image.SIZE, bytes(84),
                                   headless=m16 or m17 or m18)
    start = symbols["__start"] - mmu.BASE + mmu.PHYS
    efi[0x2800:0x3800] = previous.embedded_entry(loader.read_bytes(), ram, start, **modes)
    with mmu.guest_session(qemu, ram, efi, m12_image.SIZE, False,
                           m12=True, gic_fixture=None if timer else fixture(missing)) as cpu:
        mmu.exercise(cpu, symbols, switch, m12_image.SIZE, m12=True)
        sample = symbols[prefix + "sample"]
        state = symbols[prefix + "state"]
        mmu.require(cpu.read(sample, 64) == bytes(64) and cpu.read(state, 8) == bytes(8),
                    "stale sample or CPU_OFF marker")
        cpu.run_to(symbols[prefix + "off"])
        smc = symbols[prefix + "smc"]
        cpu.run_to(smc)
        mmu.require(cpu.read(smc, 4) == struct.pack("<I", 0xd4000003) and
                    [cpu.reg(i) for i in range(4)] == [0x84000002, 0, 0, 0], "wrong CPU_OFF")
        mmu.require(cpu.read(state, 8) == struct.pack("<Q", 7), "missing exit marker")
        mmu.require(cpu.read(symbols["_umi26_irq_stage"], 4) == bytes(4) and
                    cpu.read(symbols["_umi26_irq_count"], 8) == bytes(8), "unexpected IRQ activity")
        a = struct.unpack("<8Q", cpu.read(sample, 64))
        if timer:
            check_no_gic(cpu, symbols, profile, a)
            print(f"PASS M{profile}: UMI layout, no GIC, status 22, stopped before SMC", flush=True)
            return
        target = (2**64 - 1,) * 3 if missing else (0x70000000010, 0xe0000, 0)
        mmu.require(a[:2] == (0x2144523331494d55, 0x12) and a[2:5] == target and
                    a[5] == 2**64 - 1 and a[6] <= 7 and 0 < a[7] < 19200000, f"unexpected GIC sample {a}")
        print(f"PASS M13: UMI layout, missing={missing}, SRE skipped, stopped before SMC", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--loader", type=Path, required=True)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--m18", action="store_true", help="verify empty M18 round records without GIC")
    mode.add_argument("--m17", action="store_true", help="verify empty round records without GIC")
    mode.add_argument("--m16", action="store_true", help="verify early scheduler stop without GIC")
    mode.add_argument("--m15", action="store_true", help="verify zero pulses on missing GIC")
    mode.add_argument("--m14", action="store_true", help="require safe exit on missing GIC")
    opts = parser.parse_args()
    for absent in ((False,) if opts.m14 or opts.m15 or opts.m16 or opts.m17 or opts.m18 else (False, True)):
        probe(opts.kernel, opts.loader, opts.nm, opts.qemu, absent,
              m14=opts.m14, m15=opts.m15, m16=opts.m16, m17=opts.m17, m18=opts.m18)
