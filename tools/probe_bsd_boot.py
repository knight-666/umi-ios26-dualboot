"""Observe where a standalone virt XNU stops before normal BSD startup.

Only the existing no-provider, no-extension diagnostic is recognized.
Stop before the first panic instruction. Never change a service or continue
past an unexpected stop. A confirmed missing service returns status 3.
"""
import argparse
from pathlib import Path
import subprocess

if __package__:
    from . import probe_ram_mmu as mm
    from .probe_umi_rng import registrations
else:
    import probe_ram_mmu as mm
    from probe_umi_rng import registrations


# Every entry is watched from the start, including after its first hit.
EXPECTED = (
    "_arm_init", "_umi26_irq_selftest", "_kernel_bootstrap", "_task_init",
    "_task_create_internal", "_proc_ro_alloc", "_kernel_bootstrap_thread",
    "_umi26_trust_sample", "_trust_cache_runtime_init", "_panic",
)
# A hit here invalidates this particular diagnosis. These names do not
# imply a fixed execution order on builds that can actually enter BSD.
OTHER = (
    "_img4_interface_register", "_amfi_interface_register",
    "_load_static_trust_cache", "_machine_lockdown", "_PE_lockdown_iokit",
    "_bsd_init", "_throttle_init", "_kauth_init", "_fdt_init", "_bsd_bufferinit",
    "_vfsinit", "_IOFindBSDRoot", "_vfs_mountroot", "_VFS_MOUNT",
    "_IOSecureBSDRoot", "_VFS_ROOT", "_set_rootvnode", "_devfs_mount",
    "_bsd_utaskbootstrap", "_bsdinit_task", "_load_init_program",
)
POINTS = EXPECTED + OTHER
NEEDED = set(POINTS) | {"__start", "_start_first_cpu", "_umi26_live", "_img4if",
                        "_amfi", "_kernel_task", mm.STORAGE}
# Compare a known constant in the local image, never dump guest strings.
IMAGE4_MESSAGE = b"image4 interface not available @%s:%d\0"


def symbols_from(lines, extra=()):
    needed = NEEDED.union(extra)
    syms = {}
    addresses = set()
    for line in lines:
        fields = line.split()
        if not fields:
            continue
        name = fields[-1]
        if name.startswith(("_umi26_paired_", "_umi26_volume_", "_umi26_m1")):
            raise ValueError("expected a standalone virt diagnostic, not a paired or storage test")
        if len(fields) != 3:
            continue
        value = int(fields[0], 16)
        addresses.add(value)
        if name in needed:
            mm.require(name not in syms and value not in syms.values(), "ambiguous boot symbol")
            mm.require(mm.BASE + mm.LOAD - mm.PHYS <= value < mm.BASE + mm.TREE - mm.PHYS
                       and value % 4 == 0, "unaligned or misplaced boot symbol")
            syms[name] = value
    mm.require(syms.keys() == needed, "missing BSD startup or diagnostic symbols")
    start = syms["_trust_cache_runtime_init"]
    end = min((a for a in addresses if a > start), default=0)
    mm.require(start < end <= start + 4096, "ambiguous trust-cache function extent")
    return syms, end


def observe(cpu, syms, trust_end, ram, *, monitor=None):
    """Require evidence of the specific blocked path, not merely an absent BSD marker."""
    message = ram.find(IMAGE4_MESSAGE)
    mm.require(message >= 0 and ram.count(IMAGE4_MESSAGE) == 1, "unknown panic format")
    points = {syms[name]: name for name in POINTS}
    sequence = EXPECTED
    if monitor is not None:
        points.update({syms[name]: name for name in monitor.points})
        sequence = monitor.sequence
        mm.require(tuple(n for n in sequence if n in POINTS) == EXPECTED,
                   "monitor changed the required BSD startup sequence")
    cpu.start()
    for pc in points:
        mm.require(cpu.packet(f"Z1,{pc:x},4") == "OK", "cannot monitor startup")
    seen = []
    at_entry = False
    for expected in sequence:
        if not at_entry:
            mm.require(cpu.packet("c").startswith("T05"), "guest exited or signal changed")
        at_entry = False
        if monitor is not None and expected.startswith("return "):
            monitor.returned(cpu, expected)
            seen.append(expected)
            continue
        name = points.get(cpu.reg(32), "unknown")
        mm.require(name == expected, f"unexpected startup stop {name}, expected {expected}")
        seen.append(name)
        if monitor is not None:
            monitor.check(cpu, syms, name, points)
        if name == "_proc_ro_alloc":
            # task_init constructs kernel_task first. Only bsd_init later
            # supplies both kernproc and its process-specific RO data.
            task = int.from_bytes(cpu.read(syms["_kernel_task"], 8), "little")
            mm.require(cpu.reg(0) == cpu.reg(1) == 0 and cpu.reg(2) == task != 0
                       and cpu.reg(3) != 0, "expected only the kernel task's read-only data")
        if name in ("_umi26_trust_sample", "_trust_cache_runtime_init", "_panic"):
            mm.require(registrations(cpu, syms) == (False, False),
                       "provider state changed, review the normal boot path")
        if name == "_panic":
            caller = cpu.reg(30) - 4
            mm.require(syms["_trust_cache_runtime_init"] <= caller < trust_end and caller % 4 == 0,
                       "panic outside trust-cache initialization")
            mm.require(cpu.reg(0) == mm.BASE + mm.LOAD - mm.PHYS + message,
                       "unexpected panic reason")
            return tuple(seen)
        # Step the original instruction in TCG. Hardware breakpoints stay
        # installed, so repeated entry is observable and cannot pass silently.
        mm.require(cpu.packet("s").startswith("T05"), "unexpected single-step stop")
        # A one-instruction bootstrap trampoline can land directly on the
        # next watched entry. Check that PC against the exact next event.
        at_entry = cpu.reg(32) in points
    raise ValueError("missing panic evidence")


def run(path, code, nm, qemu):
    lines = subprocess.check_output([nm, path], text=True).splitlines()
    syms, trust_end = symbols_from(lines)
    data = path.read_bytes()
    for mib in (2047, 6335):
        size = mib << 20
        ram, efi, _ = mm.prepare(data, syms, size, code, virt=True)
        with mm.guest_session(qemu, ram, efi, size, True) as cpu:
            seen = observe(cpu, syms, trust_end, ram)
        print(f"BLOCKED {path.name} {mib} MiB: " + " -> ".join(seen), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="--virt-irq report/standalone")
    parser.add_argument("--loader", type=Path, required=True)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    args = parser.parse_args()
    try:
        code = mm.secondary_code(args.loader.read_bytes())
        for filename in ("direct.macho", "combined.macho"):
            run(args.directory / filename, code, args.nm, args.qemu)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print("BLOCKED: Image4 absent at trust-cache panic. AMFI also absent. No entry to bsd_init.")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
