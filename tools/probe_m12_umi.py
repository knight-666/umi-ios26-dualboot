"""CPU-only UMI guest. Stop at the SMC instruction before issuing CPU_OFF."""
import argparse
from pathlib import Path
import struct
import subprocess

if __package__:
    from . import m12_image, probe_ram_mmu as mmu
    from .build_loader import verify_efi
else:
    import m12_image, probe_ram_mmu as mmu
    from build_loader import verify_efi


NEEDED = mmu.STORAGE_FIELDS | {
    "__start", "_start_first_cpu", "_umi26_live", "_arm_init", "_intstack_top",
    "_bootstrap_pagetables", "_PE_init_platform", "_ml_parse_cpu_topology",
    "_arm_vm_init", "_ml_enable_monitor", "_sart_bootstrap", "_cpu_ttep", "_pe_init_fiq",
    "_umi26_irq_stage", "_umi26_irq_count", "_umi26_trust_sample",
    "_umi26_m12_off", "_umi26_m12_state", "_umi26_m12_ready",
}


def parse_symbols(lines):
    forbidden = {"_umi26_paired_off", "_umi26_paired_state", "_umi26_irq_selftest",
                 "_umi26_handle_irq"}
    symbols = {}
    for line in lines:
        fields = line.split()
        if fields and fields[-1] in forbidden:
            raise ValueError("unexpected IRQ or paired exit in M12")
        if len(fields) == 3 and fields[-1] in NEEDED:
            mmu.require(fields[2] not in symbols, "duplicate M12 symbol")
            symbols[fields[2]] = int(fields[0], 16)
    mmu.require(symbols.keys() == NEEDED, "expected the standalone M12 kernel")
    return symbols


def find_smc(blob):
    calls = [i for i in range(0, len(blob), 4) if blob[i:i+4] == struct.pack("<I", 0xd4000003)]
    mmu.require(len(calls) == 1, "expected one SMC #0 in the M12 exit")
    return calls[0]


def embedded_entry(data, ram, pc, *, m13=False, m14=False, m15=False, m16=False, m17=False, m18=False):
    """Match the entire pre-seed buffer, then take the real 4 KiB secondary stub."""
    verify_efi(data, m12=not (m13 or m14 or m15 or m16 or m17 or m18),
               m13=m13, m14=m14, m15=m15, m16=m16, m17=m17, m18=m18)
    empty = bytearray(ram)
    m12_image.clear_seed(empty)
    mmu.require(data.count(empty) == 1, "EFI kernel or its boot arguments changed")
    pe, = struct.unpack_from("<I", data, 60)
    header, = struct.unpack_from("<H", data, pe + 20)
    name, span, rva, length, raw = struct.unpack_from("<8s4I", data, pe + 24 + header)
    off = 0x2800 - rva
    mmu.require(name.rstrip(b"\0") == b".text" and 0 <= off <= min(span, length) - 4096,
                "review M12 EFI text layout")
    stub = data[raw+off:raw+off+4096]
    mmu.require(stub[112:128] == struct.pack("<QQ", pc, mmu.ARGS), "M12 addresses changed")
    return stub


def run(path, nm, qemu, entry, size, *, packed=None):
    symbols = parse_symbols(subprocess.check_output([nm, path], text=True).splitlines())
    ram, efi, switch = mmu.prepare(path.read_bytes(), symbols, size, entry)
    live, state = symbols["_umi26_live"], symbols["_umi26_m12_state"]
    if packed is not None:
        start = symbols["__start"] - mmu.BASE + mmu.PHYS
        efi[0x2800:0x3800] = embedded_entry(packed, ram, start)
    first = symbols["_umi26_m12_off"]
    span = symbols["_pe_init_fiq"] - first
    mmu.require(0 < span <= 512 and span % 4 == 0, "unexpected M12 exit layout")
    with mmu.guest_session(qemu, ram, efi, size, False, m12=packed is not None) as cpu:
        mmu.exercise(cpu, symbols, switch, size, m12=packed is not None)
        mmu.require(cpu.read(state, 8) == bytes(8), "premature exit marker")
        cpu.run_to(first)
        cpu.run_to(first + find_smc(cpu.read(first, span)))
        mmu.require([cpu.reg(i) for i in range(4)] == [0x84000002, 0, 0, 0], "wrong CPU_OFF")
        mmu.require(cpu.read(state, 8) == struct.pack("<Q", 7), "missing core 7 exit marker")
        mmu.require(cpu.read(symbols["_umi26_irq_stage"], 4) == bytes(4) and
                    cpu.read(symbols["_umi26_irq_count"], 8) == bytes(8), "unexpected IRQ activity")
        mmu.check_channel(cpu.read(live, mmu.channel_bytes(symbols)), live, 4)
        root = int.from_bytes(cpu.read(symbols["_cpu_ttep"], 8), "little")
        mmu.require(mmu.ARGS + 16384 <= root <= mmu.PHYS + size - 16384 and
                    root == cpu.reg("TTBR1_EL1") & 0xfffffffffffe, "wrong final TTBR1")
    print(f"PASS {path.name} {size >> 20} MiB, cpu_ttep={root:#x}, stage 4, IRQ 0, "
          "marker 7, stopped before SMC CPU_OFF", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--loader", type=Path, required=True)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    opts = parser.parse_args()
    data = opts.loader.read_bytes()
    if b"OKAYM12-" in data:
        run(opts.directory / "direct.macho", opts.nm, opts.qemu, bytes(84),
            m12_image.SIZE, packed=data)
        raise SystemExit(0)
    entry = mmu.secondary_code(data)
    for name in ("direct.macho", "combined.macho"):
        for mib in (2047, 6335):
            run(opts.directory / name, opts.nm, opts.qemu, entry, mib << 20)
