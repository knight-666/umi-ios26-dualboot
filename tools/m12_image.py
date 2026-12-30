"""Stage a locally linked, stage-4-only ARM64 XNU in a private EFI build."""
import hashlib
from pathlib import Path
import struct
import subprocess

if __package__:
    from . import probe_ram_mmu as mmu
else:
    import probe_ram_mmu as mmu

SIZE = 0x7ff00000
RAM_BYTES = 0x1000000
FIELDS = {"__start", "_start_first_cpu", "_umi26_live", "_umi26_trust_sample",
          "_cpu_ttep", "_bootstrap_pagetables", "_umi26_irq_stage", "_umi26_irq_count",
          "_ml_enable_monitor", "_sart_bootstrap", "_umi26_check_early", "_arm_vm_init"}


def collect_symbols(lines, virtual, m13=False):
    family = "m13" if m13 else "paired" if virtual else "m12"
    need = FIELDS | {f"_umi26_{family}_off", f"_umi26_{family}_state"}
    if m13:
        need.update({"_umi26_m13_ready", "_umi26_m13_sample",
                     "_umi26_m13_hvc" if virtual else "_umi26_m13_smc"})
    elif virtual:
        need.add("_umi26_paired_hold")
    wrong = tuple(f"_umi26_{v}_" for v in ("paired", "m12", "m13") if v != family)
    forbidden = {"_umi26_irq_selftest", "_umi26_m13_smc" if virtual else "_umi26_m13_hvc"}
    values = {}
    for line in lines:
        parts = line.split()
        if len(parts) != 3:
            continue
        value, _, name = parts
        if name.startswith(wrong) or name in forbidden:
            raise ValueError("mixed or incompatible XNU diagnostic")
        if name in need:
            if name in values:
                raise ValueError("duplicate XNU diagnostic symbol")
            values[name] = int(value, 16)
    if values.keys() != need:
        raise ValueError(f"missing {family} diagnostic symbols: {sorted(need - values.keys())}")
    return values


def clear_seed(ram):
    key = b"random-seed".ljust(32, b"\0") + struct.pack("<I", 256)
    start, end = mmu.TREE - mmu.LOAD, mmu.ARGS - mmu.LOAD
    length, = struct.unpack_from("<I", ram, end + 104)
    if not 8 <= length <= end - start or ram.count(key, start, start + length) != 1:
        raise ValueError("no unique seed property in the staged tree")
    pos = ram.index(key, start, start + length) + len(key)
    if pos + 256 > start + length:
        raise ValueError("seed extends past tree")
    ram[pos:pos+256] = bytes(256)
    return pos


def stage(tmp, image, nm="llvm-nm", *, virtual=False, m13=False):
    if image.stat().st_size > 0x4000000:
        raise ValueError("oversize kernel")
    data = image.read_bytes()
    if subprocess.check_output([nm, "-u", image]).strip():
        raise ValueError("unresolved kernel references")
    syms = collect_symbols(subprocess.check_output([nm, image], text=True).splitlines(), virtual, m13)
    ram, _, _ = mmu.prepare(data, syms, SIZE, bytes(84), paired=virtual)
    if len(ram) != RAM_BYTES:
        raise ValueError("wrong XNU memory layout")
    # Remove the QEMU fixture seed. Only obtain a fresh one at runtime on umi.
    seed = clear_seed(ram)
    offsets = {}
    for key, name, width in (
            ("ENTRY", "__start", 4), ("LIVE", "_umi26_live", 266),
            ("TTEP", "_cpu_ttep", 8), ("IRQ", "_umi26_irq_stage", 4),
            ("COUNT", "_umi26_irq_count", 8), ("BOOT", "_bootstrap_pagetables", 32768),
            ("OFF", "_umi26_m13_state" if m13 else "_umi26_paired_state" if virtual else "_umi26_m12_state", 8)):
        phys = syms[name] - mmu.BASE + mmu.PHYS
        if not mmu.LOAD <= phys <= mmu.TREE - width or phys % (4 if width == 4 else 8):
            raise ValueError(f"invalid symbol address for {name}")
        off = phys - mmu.LOAD
        if key in ("OFF", "IRQ", "COUNT") and any(ram[off:off+width]):
            raise ValueError("stale CPU 7 result")
        offsets[key] = phys
    if len(set(offsets.values())) != len(offsets) or offsets["BOOT"] % 16384:
        raise ValueError("unexpected kernel layout")
    if m13:
        sample = syms["_umi26_m13_sample"] - mmu.BASE + mmu.PHYS
        if (not mmu.LOAD <= sample <= mmu.TREE - 128 or sample % 128 or
                any(ram[sample - mmu.LOAD:sample - mmu.LOAD + 64]) or
                any(sample <= a < sample + 64 for a in offsets.values())):
            raise ValueError("invalid M13 status record")
        offsets["SAMPLE"] = sample
    elif virtual:
        hold = syms["_umi26_paired_hold"] - mmu.BASE + mmu.PHYS
        if not mmu.LOAD <= hold <= mmu.TREE - 8 or hold % 8 or any(
                ram[hold - mmu.LOAD:hold - mmu.LOAD + 8]):
            raise ValueError("invalid QEMU hold marker")
        offsets["HOLD"] = hold
    offsets["SEED"] = mmu.LOAD + seed
    tmp = Path(tmp)
    (tmp / "m12.bin").write_bytes(ram)
    text = "".join(f"#define M12_{k} {v:#x}ULL\n" for k, v in offsets.items())
    text += f'#define M12_PC_WORD ".quad {offsets["ENTRY"]:#x}\\n"\n'
    text += f"#define M12_VIRTUAL {int(virtual)}\n"
    (tmp / "m12-config.h").write_text(text)
    print(f"Local {'QEMU' if virtual else 'umi'} XNU {image.name}, "
          f"sha256={hashlib.sha256(data).hexdigest()}, entry={offsets['ENTRY']:#x}", flush=True)
    return ram
