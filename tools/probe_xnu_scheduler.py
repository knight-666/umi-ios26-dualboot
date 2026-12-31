"""Observe the first XNU thread switch in the isolated QEMU virt build."""
import argparse
from pathlib import Path
import subprocess

if __package__:
    from . import probe_ram_mmu as mmu
else:
    import probe_ram_mmu as mmu


SCHEDULER = {"_kernel_thread_create", "_kernel_bootstrap_thread", "_load_context",
             "_machine_load_context", "_sched_startup", "_kernel_thread_start_priority",
             "_sched_init_thread", "_thread_daemon_init", "_thread_call_initialize",
             "_thread_bind", "_pulse"}
REQUIRED = SCHEDULER | mmu.STORAGE_FIELDS | mmu.probe_umi_rng.SYMBOLS | {
    "__start", "_start_first_cpu", "_umi26_live", "_arm_init", "_intstack_top",
    "_bootstrap_pagetables", "_PE_init_platform", "_ml_parse_cpu_topology",
    "_arm_vm_init", "_ml_enable_monitor", "_sart_bootstrap", "_cpu_ttep",
    "_pe_init_fiq", "_umi26_irq_stage", "_umi26_handle_irq", "_umi26_irq_count",
    "_umi26_irq_selftest", "_sleh_irq", "_rtclock_intr", "_kernel_bootstrap",
    "_umi26_trust_sample", "_img4_interface_register", "_amfi_interface_register",
}


def collect_symbols(lines):
    symbols = {}
    for line in lines:
        fields = line.split()
        if len(fields) != 3:
            continue
        name = fields[-1]
        if name.startswith(("_umi26_paired_", "_umi26_m12_", "_umi26_m13_",
                            "_umi26_m14_", "_umi26_m15_", "_umi26_m16_", "_umi26_m17_", "_umi26_m18_")):
            raise ValueError("requires the single CPU virt IRQ kernel")
        if name in REQUIRED:
            mmu.require(name not in symbols, "duplicate symbol " + name)
            symbols[name] = int(fields[0], 16)
    mmu.require(symbols.keys() == REQUIRED, "missing symbols: " + str(sorted(REQUIRED - symbols.keys())))
    return symbols


def trace_switch(cpu, symbols):
    """Check the creation results against the actual ARM64 current-thread register."""
    def create(call, target):
        # Other services can use the same thread creation entry first.
        for _ in range(32):
            cpu.run_to(symbols[call])
            if cpu.reg(0) == symbols[target]:
                break
            mmu.require(cpu.packet("s").startswith("T05") and cpu.reg(32) != symbols[call],
                        "cannot step past unrelated thread creation")
        else:
            raise ValueError("missing continuation for " + call)
        out = cpu.reg(3)
        cpu.run_to(cpu.reg(30))
        mmu.require(cpu.reg(0) == 0, "failed " + call)
        thread = int.from_bytes(cpu.read(out, 8), "little")
        mmu.require(thread != 0, "missing output for " + call)
        return thread

    def check_thread(name, expected):
        cpu.run_to(symbols[name])
        mmu.require(cpu.reg("TPIDR_EL1") == expected, "unexpected current thread in " + name)

    boot = create("_kernel_thread_create", "_kernel_bootstrap_thread")
    for name in ("_load_context", "_machine_load_context"):
        cpu.run_to(symbols[name])
        mmu.require(cpu.reg(0) == boot, "wrong target in " + name)
    check_thread("_kernel_bootstrap_thread", boot)
    check_thread("_sched_startup", boot)
    sched = create("_kernel_thread_start_priority", "_sched_init_thread")
    mmu.require(sched != boot, "scheduler and bootstrap share an identity")
    # A newly created thread need not run before thread_daemon_init.
    # The baseline only attests creation and the bootstrap identity.
    check_thread("_thread_daemon_init", boot)
    check_thread("_thread_call_initialize", boot)
    check_thread("_thread_bind", boot)
    return boot


class SchedulerTrace:
    """Add observations to the existing IRQ and provider probes without guest writes."""
    def __init__(self, guest, symbols):
        self.guest = guest
        self.reg = guest.reg
        self.read = guest.read
        self.symbols = symbols
        self.boot = None
        self.queued = False
        self.stopped = False
        # Keep these breakpoints armed even if a prior expected event never occurs.
        # A callback before the stop would require a different test and report.
        for name in ("_trust_cache_runtime_init", "_pulse"):
            mmu.require(guest.packet(f"Z1,{symbols[name]:x},4") == "OK",
                        "cannot monitor " + name)

    def run_to(self, pc):
        mmu.require(not self.stopped, "cannot continue past the observation boundary")
        if pc == self.symbols["_trust_cache_runtime_init"]:
            mmu.require(self.queued, "missing delayed call")
            self.stopped = True
            mmu.require(self.guest.packet("c").startswith("T05") and self.reg(32) == pc,
                        "unexpected stop before trust cache entry")
        elif pc == self.symbols["_minicrypto_init"]:
            mmu.require(self.boot is None, "duplicate bootstrap trace")
            self.boot = trace_switch(self.guest, self.symbols)
            self.guest.run_to(pc)
        else:
            self.guest.run_to(pc)
            if pc == self.symbols["_thread_call_enter_delayed"]:
                mmu.require(self.boot is not None and self.reg("TPIDR_EL1") == self.boot,
                            "wrong thread scheduling the delayed call")
                self.queued = True


def probe(path, nm, qemu, size, code):
    symbols = collect_symbols(subprocess.check_output([nm, path], text=True).splitlines())
    ram, efi, switch = mmu.prepare(path.read_bytes(), symbols, size, code, virt=True)
    with mmu.guest_session(qemu, ram, efi, size, True) as guest:
        mmu.exercise(guest, symbols, switch, size)
        trace = SchedulerTrace(guest, symbols)
        mmu.exercise_irq(trace, symbols)
        mmu.require(trace.stopped, "trust cache entry not reached")
    print(f"PASS {path.name} {size >> 20} MiB: QEMU virt, first bootstrap thread active, "
          "scheduler thread created, thread calls initialized, heartbeat queued only", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--loader", type=Path, required=True)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    args = parser.parse_args()
    entry = mmu.secondary_code(args.loader.read_bytes())
    for filename in ("direct.macho", "combined.macho"):
        for mib in (2047, 6335):
            probe(args.directory / filename, args.nm, args.qemu, mib << 20, entry)
    print("BLOCKED: stopped at trust cache entry. Image4 and AMFI unregistered.")
    raise SystemExit(3)
