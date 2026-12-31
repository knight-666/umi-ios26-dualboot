"""Stage one locally linked ARM64 XNU diagnostic in a private EFI build."""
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
ROUNDS_BYTES = 600 * 64
BLOCK_IO = ("_umi26_block_strategy", "_umi26_block_done")
VOLUME_DRIVER = frozenset((*BLOCK_IO, "_umi26_block_init", "_umi26_block_finish"))
PROBE_WORKERS = {
    "disk": ("_umi26_disk_read", "_umi26_disk_check"),
    "block": ("_umi26_block_submit", "_umi26_block_check", *BLOCK_IO),
    "volume": ("_umi26_volume_run", "_umi26_volume_check", "_umi26_volume_read_sector", *BLOCK_IO),
}
FIELDS = {"__start", "_start_first_cpu", "_umi26_live", "_umi26_trust_sample",
          "_cpu_ttep", "_bootstrap_pagetables", "_umi26_irq_stage", "_umi26_irq_count",
          "_ml_enable_monitor", "_sart_bootstrap", "_umi26_check_early", "_arm_vm_init"}


def _probe_name(disk_probe, block_probe, volume_probe):
    return "volume" if volume_probe else "block" if block_probe else "disk" if disk_probe else None


def _family(virtual, m13, m14, m15, m16, m17=False, m18=False,
            disk_probe=False, block_probe=False, volume_probe=False):
    storage = sum((disk_probe, block_probe, volume_probe))
    if storage > 1:
        raise ValueError("select only one storage probe")
    if storage and not (virtual and m18):
        raise ValueError("storage probe requires virtual M18")
    if sum((m13, m14, m15, m16, m17, m18)) > 1:
        raise ValueError("select one XNU diagnostic")
    if m18:
        return "m18"
    if m17:
        return "m17"
    if m16:
        return "m16"
    if m15:
        return "m15"
    if m13 or m14:
        return "m14" if m14 else "m13"
    return "paired" if virtual else "m12"


def collect_symbols(lines, virtual, m13=False, m14=False, m15=False, m16=False, m17=False,
                    m18=False, disk_probe=False, block_probe=False, volume_probe=False):
    family = _family(virtual, m13, m14, m15, m16, m17, m18, disk_probe, block_probe, volume_probe)
    need = FIELDS | {f"_umi26_{family}_off", f"_umi26_{family}_state"}
    probe = _probe_name(disk_probe, block_probe, volume_probe)
    if probe:
        need.update(PROBE_WORKERS[probe])
        need.add(f"_umi26_{probe}_result")
    if m16 or m17 or m18:
        need.update({f"_umi26_{family}_after_spllo", f"_umi26_{family}_worker"})
    if m17 or m18:
        need.add(f"_umi26_{family}_rounds")
    if m15:
        need.add("_umi26_m15_pulses")
    if m13 or m14 or m15 or m16 or m17 or m18:
        need.update({f"_umi26_{family}_ready", f"_umi26_{family}_sample",
                     f"_umi26_{family}_hvc" if virtual else f"_umi26_{family}_smc"})
    elif virtual:
        need.add("_umi26_paired_hold")
    wrong = tuple(f"_umi26_{v}_" for v in ("paired", "m12", "m13", "m14", "m15", "m16", "m17", "m18") if v != family)
    forbidden = {"_umi26_irq_selftest", f"_umi26_{family}_smc" if virtual else f"_umi26_{family}_hvc"}
    values = {}
    for line in lines:
        parts = line.split()
        if not probe and parts and parts[-1].startswith("_umi26_ramdisk_"):
            raise ValueError("unexpected shared RAM disk helper")
        if not disk_probe and parts and parts[-1].startswith("_umi26_disk_"):
            raise ValueError("unexpected disk probe symbol")
        if not volume_probe and parts and parts[-1].startswith("_umi26_volume_"):
            raise ValueError("unexpected volume probe symbol")
        # The volume reader shares the block driver, never its test or result.
        if (not block_probe and parts and parts[-1].startswith("_umi26_block_") and
                not (volume_probe and parts[-1] in VOLUME_DRIVER)):
            raise ValueError("unexpected block probe symbol")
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


def stage(tmp, image, nm="llvm-nm", *, virtual=False, m13=False, m14=False, m15=False,
          m16=False, m17=False, m18=False, disk_probe=False, block_probe=False, volume_probe=False):
    family = _family(virtual, m13, m14, m15, m16, m17, m18, disk_probe, block_probe, volume_probe)
    if image.stat().st_size > 0x4000000:
        raise ValueError("oversize kernel")
    data = image.read_bytes()
    if subprocess.check_output([nm, "-u", image]).strip():
        raise ValueError("unresolved kernel references")
    lines = subprocess.check_output([nm, image], text=True).splitlines()
    syms = collect_symbols(lines, virtual, m13, m14, m15, m16, m17, m18,
                           disk_probe, block_probe, volume_probe)
    ram, _, _ = mmu.prepare(data, syms, SIZE, bytes(84), paired=virtual, headless=m16 or m17 or m18)
    if len(ram) != RAM_BYTES:
        raise ValueError("wrong XNU memory layout")
    if (m16 or m17 or m18) and any(ram[mmu.ARGS - mmu.LOAD + 40:mmu.ARGS - mmu.LOAD + 88]):
        raise ValueError(f"{family.upper()} must not have a framebuffer")
    # Remove the QEMU fixture seed. Only obtain a fresh one at runtime on umi.
    seed = clear_seed(ram)
    offsets = {}
    spans = []
    for key, name, width in (
            ("ENTRY", "__start", 4), ("LIVE", "_umi26_live", 266),
            ("TTEP", "_cpu_ttep", 8), ("IRQ", "_umi26_irq_stage", 4),
            ("COUNT", "_umi26_irq_count", 8), ("BOOT", "_bootstrap_pagetables", 32768),
            ("OFF", f"_umi26_{family}_state", 8)):
        phys = syms[name] - mmu.BASE + mmu.PHYS
        if not mmu.LOAD <= phys <= mmu.TREE - width or phys % (4 if width == 4 else 8):
            raise ValueError(f"invalid symbol address for {name}")
        off = phys - mmu.LOAD
        if key in ("OFF", "IRQ", "COUNT") and any(ram[off:off+width]):
            raise ValueError("stale CPU 7 result")
        offsets[key] = phys
        spans.append((phys, phys + width))
    if len(set(offsets.values())) != len(offsets) or offsets["BOOT"] % 16384:
        raise ValueError("unexpected kernel layout")
    if m15 or m16 or m17 or m18:
        for index, (start, end) in enumerate(spans):
            if any(lo < end and start < hi for lo, hi in spans[:index]):
                raise ValueError(f"overlapping {family.upper()} kernel fields")
    if m13 or m14 or m15 or m16 or m17 or m18:
        sample = syms[f"_umi26_{family}_sample"] - mmu.BASE + mmu.PHYS
        if (not mmu.LOAD <= sample <= mmu.TREE - 128 or sample % 128 or
                any(ram[sample - mmu.LOAD:sample - mmu.LOAD + 64]) or
                any(lo < sample + 64 and sample < hi for lo, hi in spans)):
            raise ValueError(f"invalid {family.upper()} status record")
        offsets["SAMPLE"] = sample
        if m15 or m17 or m18:
            spans.append((sample, sample + 64))
            key, width = ("PULSES", 6 * 128) if m15 else ("ROUNDS", ROUNDS_BYTES)
            array = syms[f"_umi26_{family}_{key.lower()}"] - mmu.BASE + mmu.PHYS
            start = array - mmu.LOAD
            if (not mmu.LOAD <= array <= mmu.TREE - width or array % 128 or
                    any(ram[start:start + width]) or
                    any(lo < array + width and array < hi for lo, hi in spans)):
                raise ValueError("invalid M15 pulse array" if m15 else f"invalid {family.upper()} round array")
            offsets[key] = array
            spans.append((array, array + width))
    elif virtual:
        hold = syms["_umi26_paired_hold"] - mmu.BASE + mmu.PHYS
        if not mmu.LOAD <= hold <= mmu.TREE - 8 or hold % 8 or any(
                ram[hold - mmu.LOAD:hold - mmu.LOAD + 8]):
            raise ValueError("invalid QEMU hold marker")
        offsets["HOLD"] = hold
    probe = _probe_name(disk_probe, block_probe, volume_probe)
    if probe:
        for name in PROBE_WORKERS[probe]:
            pc = syms[name] - mmu.BASE + mmu.PHYS
            if (not mmu.LOAD <= pc <= mmu.TREE - 4 or pc % 4 or
                    any(lo < pc + 4 and pc < hi for lo, hi in spans)):
                raise ValueError(f"invalid {probe} worker {name}")
            spans.append((pc, pc + 4))
        record = syms[f"_umi26_{probe}_result"] - mmu.BASE + mmu.PHYS
        if (not mmu.LOAD <= record <= mmu.TREE - 128 or record % 128 or
                any(ram[record - mmu.LOAD:record - mmu.LOAD + 64]) or
                any(lo < record + 64 and record < hi for lo, hi in spans)):
            raise ValueError(f"invalid {probe} result record")
        offsets[probe.upper()] = record
    offsets["SEED"] = mmu.LOAD + seed
    tmp = Path(tmp)
    (tmp / "m12.bin").write_bytes(ram)
    text = "".join(f"#define M12_{k} {v:#x}ULL\n" for k, v in offsets.items())
    text += f'#define M12_PC_WORD ".quad {offsets["ENTRY"]:#x}\\n"\n'
    text += f"#define M12_VIRTUAL {int(virtual)}\n"
    text += f"#define M12_PROFILE {family[1:] if family != 'paired' else 12}\n"
    (tmp / "m12-config.h").write_text(text)
    print(f"Local {'QEMU' if virtual else 'umi'} XNU {image.name}, "
          f"sha256={hashlib.sha256(data).hexdigest()}, entry={offsets['ENTRY']:#x}", flush=True)
    return ram
