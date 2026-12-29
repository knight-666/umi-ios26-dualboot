"""QEMU-only supervisor plus standalone XNU. No phone or partition access."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

if __package__:
    from . import probe_ram_mmu as mmu
else:
    import probe_ram_mmu as mmu

SUPERVISOR = mmu.EFI + 0x40000
ARRIVAL = mmu.EFI + 0x2c200
NEEDED = {"__start", "_start_first_cpu", "_umi26_live", "_umi26_paired_off",
          "_umi26_paired_state", "_umi26_irq_count", "_umi26_irq_stage", "_umi26_trust_sample"}
ERRORS = {1: "wrong boot core, EL or clock", 2: "CPU 7 not initially off", 3: "CPU_ON failed",
          4: "AFFINITY_INFO failed", 5: "invalid arrival, stage or exit", 6: "CPU 7 timeout"}


def assemble():
    source = Path(__file__).resolve().parents[1] / "kernel/umi26_supervisor.inc"
    with tempfile.TemporaryDirectory() as tmp:
        obj = Path(tmp) / "cpu0.o"
        binary = Path(tmp) / "cpu0.bin"
        subprocess.run(["clang", "--target=aarch64-none-elf", "-x", "assembler",
                        "-c", source, "-o", obj], check=True)
        subprocess.run(["llvm-objcopy", "-O", "binary", "--only-section=.text",
                        obj, binary], check=True)
        data = binary.read_bytes()
        mmu.require(len(data) == 0x270 and data[0x240:] == bytes(48), "wrong supervisor layout")
        return data


def parse_symbols(lines):
    symbols = {}
    for line in lines:
        fields = line.split()
        if len(fields) == 3 and fields[2] in NEEDED:
            mmu.require(fields[2] not in symbols, "duplicate paired symbol")
            symbols[fields[2]] = int(fields[0], 16)
        if fields[-1:] == ["_umi26_irq_selftest"]:
            raise ValueError("IRQ test build cannot run in paired mode")
    mmu.require(symbols.keys() == NEEDED, "expected a standalone --paired kernel")
    return symbols


def physical(symbols, name):
    addr = symbols[name] - mmu.BASE + mmu.PHYS
    mmu.require(mmu.LOAD <= addr <= mmu.TREE - 8 and addr % 4 == 0, "bad physical address")
    return addr


def check_result(status, stage, arrived, online, fault):
    expected = {None: (0, 4, 1), "silent": (6, 0, 0), "stalled": (6, 0, 1)}[fault]
    mmu.require((status, stage, arrived) == expected,
                f"{ERRORS.get(status, 'unexpected result')}, stage={stage}, arrived={arrived}")
    mmu.require(not fault or online == 1, "waiting core was never observed online")


def run(path, symbols, qemu, size, code, supervisor, fault=None):
    ram, efi, _ = mmu.prepare(path.read_bytes(), symbols, size, code, paired=True)
    live = physical(symbols, "_umi26_live")
    state = physical(symbols, "_umi26_paired_state")
    # Control cases park the core before EFI or immediately after its handoff.
    # Neither modifies the instructions of the loader or XNU.
    entry = SUPERVISOR + 0x210 if fault == "silent" else mmu.EFI + 0x1240
    if fault == "stalled":
        struct.pack_into("<Q", efi, 0x30000, SUPERVISOR + 0x210)
    efi.extend(bytes(SUPERVISOR - mmu.EFI - len(efi)))
    efi.extend(supervisor)
    struct.pack_into("<6Q", efi, SUPERVISOR - mmu.EFI + 0x240, entry, mmu.EFI + 0x30000,
                     ARRIVAL, live, state, 19200000)
    with mmu.guest_session(qemu, ram, efi, size, True, supervisor=SUPERVISOR) as cpu:
        cpu.start(set_request=False)
        mmu.require(cpu.reg(32) == SUPERVISOR, "unexpected primary entry")
        mmu.require(cpu.read(state, 8) == bytes(8) and cpu.read(ARRIVAL, 8) == bytes(8),
                    "stale CPU 7 state")
        # Only break on CPU 0 after the supervisor has reached a verdict.
        cpu.run_to(SUPERVISOR + 0x200)
        check_result(cpu.reg(0), cpu.reg(25), cpu.reg(26), cpu.reg(27), fault)
        mmu.require(cpu.read(ARRIVAL, 8) == struct.pack("<Q", int(fault != "silent")) and
                    cpu.read(state, 8) == struct.pack("<Q", 0 if fault else 7),
                    "arrival or CPU_OFF marker mismatch")
        for name, width in (("_umi26_irq_stage", 4), ("_umi26_irq_count", 8)):
            mmu.require(cpu.read(physical(symbols, name), width) == bytes(width),
                        "unexpected IRQ activity")
        raw = cpu.read(live, mmu.channel_bytes(symbols))
        mmu.check_channel(raw, symbols["_umi26_live"], 0 if fault else 4)
        mmu.require(raw[185:201] == b"UMI: RAM DT OK \n", "wrong fourth milestone")
    result = (f"{fault} CPU 7 timed out as expected, no XNU entry" if fault else
              "CPU 0 -> PSCI CPU_ON -> EFI -> XNU stage 4 -> CPU 7 off before GIC")
    print(f"PASS {path.name} {size >> 20} MiB: QEMU only, {result}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--loader", required=True, type=Path)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    opts = parser.parse_args()
    supervisor = assemble()
    code = mmu.secondary_code(opts.loader.read_bytes())
    for name in ("direct.macho", "combined.macho"):
        path = opts.directory / name
        symbols = parse_symbols(subprocess.check_output([opts.nm, path], text=True).splitlines())
        if name == "direct.macho":
            for fault in ("silent", "stalled"):
                run(path, symbols, opts.qemu, 2047 << 20, code, supervisor, fault)
        for mib in (2047, 6335):
            run(path, symbols, opts.qemu, mib << 20, code, supervisor)
