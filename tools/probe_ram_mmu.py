"""Run the XNU bootstrap in a CPU-only guest or a separate virt GICv3 test build."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

if __package__:
    from . import probe_umi_rng
    from .ram_guest_tree import guest_tree
    from .probe_ram_entry import BASE, inspect, secondary_code
else:
    import probe_umi_rng
    from ram_guest_tree import guest_tree
    from probe_ram_entry import BASE, inspect, secondary_code

PHYS = 0x100000000  # Test window above the display and payload reservations
EFI = PHYS + 0x2000000
LOAD = PHYS + 0x3000000
ARGS = PHYS + 0x4000000 - 0x4000
# This UMI configuration has an unlocked DT. Keep the ADT above kernel
# segments, separate from any future verified cache below segLOWEST.
TREE = ARGS - 0x10000
STORAGE = "_umi26_trust_workspace"
STORAGE_FIELDS = {STORAGE, "_trust_cache_mut_rt", "_trust_cache_rt", "_trust_cache_rt_storage",
                  "_trust_cache_rt_lock", "_segLOWEST", "_segTRUSTCACHE", "_segSizeTRUSTCACHE"}
MAGIC = b"XNULIVE!"
LEGACY_BYTES = 137 + 96 + 1
TRUST_BYTES = LEGACY_BYTES + 32


def channel_bytes(symbols):
    return TRUST_BYTES if "_umi26_trust_sample" in symbols else LEGACY_BYTES


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_storage(cpu, symbols):
    def read64(key):
        return int.from_bytes(cpu.read(symbols[key], 8), "little")

    start = symbols[STORAGE]
    require(start % 64 == 0 and read64("_trust_cache_mut_rt") == start,
            "wrong mutable runtime address or alignment")
    require(read64("_trust_cache_rt") == symbols["_trust_cache_rt_storage"],
            "wrong runtime address")
    require(all(not start <= symbols[key] < start + 64 for key in STORAGE_FIELDS - {STORAGE}),
            "trust storage overlaps another symbol")
    require(cpu.read(start, 64) == bytes(64), "mutable runtime is not zero before initialization")
    require(read64("_segLOWEST") >= BASE + LOAD - PHYS and
            not read64("_segTRUSTCACHE") and not read64("_segSizeTRUSTCACHE"),
            "unexpected kernel boundary or external trust cache")


def prepare(data, symbols, size, code, virt=False, paired=False, *, headless=False, lab_module=None):
    pc, entry = inspect(data, symbols)
    ram = bytearray(ARGS + 0x4000 - LOAD)
    offset = 32
    live = symbols["_umi26_live"]
    backed = False
    writable = False
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, n = struct.unpack_from("<II", data, offset)
        if cmd == 25:
            name, va, span, off, length, _, prot = struct.unpack_from("<16s4QII", data, offset + 8)
            start = va - BASE + PHYS - LOAD
            if span:
                require(0 <= start <= TREE - LOAD - span, "segment outside simulated kernel window")
                ram[start:start + length] = data[off:off + length]
                if STORAGE in symbols and va <= symbols[STORAGE] <= va + span - 64:
                    writable = name.rstrip(b"\0") == b"__DATA" and prot == 3
                if va <= live and live + channel_bytes(symbols) <= va + length:
                    backed = name.rstrip(b"\0") == b"__DATA" and prot == 3
        offset += n
    require(STORAGE not in symbols or writable, "mutable runtime outside writable data")
    location = live - BASE + PHYS - LOAD
    require(backed and live % 64 == 0 and ram.count(MAGIC) == 1
            and ram.find(MAGIC) == location, "missing, ambiguous or misplaced heartbeat")
    check_channel(ram[location:location + channel_bytes(symbols)], live, 0)
    tree = guest_tree(PHYS, size, virt, paired, lab_module=lab_module, tree_pa=TREE)
    require(len(tree) <= ARGS - TREE, "tree exceeds reservation")
    ram[TREE - LOAD:TREE - LOAD + len(tree)] = tree
    struct.pack_into("<HHIQQQQ", ram, ARGS - LOAD, 2, 2, 0, BASE, PHYS, size, ARGS + 16384)
    # The EFI supervisor owns the screen during scheduler trials.
    if not headless:
        struct.pack_into("<6Q", ram, ARGS - LOAD + 40, 0x9c000000, 0, 4320, 1080, 2340, 32)
    struct.pack_into("<QI1024s", ram, ARGS - LOAD + 96, BASE + TREE - PHYS, len(tree),
                     b"bootcpu=0 cpus=1" if virt else b"bootcpu=7 cpus=1")
    struct.pack_into("<QQ", ram, ARGS - LOAD + 0x470, 0, size)
    # Locate MSR SCTLR_EL1, X0 in the cold path, without changing any instructions.
    start = entry - BASE + PHYS - LOAD
    candidates = [i for i in range(start, start + 0x400, 4)
                  if ram[i:i+8] == struct.pack("<II", 0xd5181000, 0xd5033fdf)]
    require(len(candidates) == 1, "unexpected MMU enable site")
    efi = bytearray(0x31000)
    efi[0x1240:0x1240+84] = code
    struct.pack_into("<Q", efi, 0x2c060 + 24, 0x30d01805)
    struct.pack_into("<Q", efi, 0x2c060 + 40, 0x300000)
    struct.pack_into("<QQ", efi, 0x30000, pc - BASE + PHYS, ARGS)
    return ram, efi, LOAD + candidates[0]


def check_channel(raw, live, stage):
    require(len(raw) in (LEGACY_BYTES, TRUST_BYTES) and raw[-1] == 0, "invalid log size or terminator")
    capacity = len(raw) - 138
    fields = struct.unpack_from("<12Q", raw)
    require(fields == (int.from_bytes(MAGIC, "little"), stage, live + 137, live + 128,
                       live + 132, live + 136, capacity, 0, 0, 0, 0x324556494c554e58, 0),
            "unexpected loader pointers or heartbeat")
    used = capacity if stage == 6 else 16 * stage
    require(struct.unpack_from("<IIB", raw, 128) == (used, 0, 0)
            and (stage == 6 or not any(raw[233:]))
            and all(raw[137 + i * 16:153 + i * 16].endswith(b"\n") for i in range(max(6, used // 16))),
            "invalid progress log")


def check_trust(raw, slots):
    if len(raw) == TRUST_BYTES:
        for offset, label, present in zip((233, 249), (b"IMG4  ", b"AMFI  "), slots):
            state = raw[offset + 6:offset + 16]
            allowed = (b"present  \n", b"check ABI\n", b"no API   \n") if present else (b"missing  \n",)
            require(raw[offset:offset + 6] == label and state in allowed,
                    "trust log disagrees with registration slots")
    require(slots == (False, False), "registration changed, review provider ABI and verification")


class Guest:
    """Only a private local socket inside a temporary directory, no TCP or disks."""
    def __init__(self, sock):
        self.sock = sock
        self.stream = sock.makefile("rb", buffering=8192)

    def packet(self, command):
        buf = command.encode()
        self.sock.sendall(b"$" + buf + b"#%02x" % (sum(buf) & 255))
        require(self.stream.read(2) == b"+$", "unexpected QEMU reply")
        reply = bytearray()
        while len(reply) <= 4096:
            c = self.stream.read(1)
            require(c, "QEMU disconnected")
            if c == b"#":
                require(int(self.stream.read(2), 16) == sum(reply) & 255, "bad QEMU checksum")
                self.sock.sendall(b"+")
                return reply.decode()
            reply.extend(c)
        raise ValueError("oversized QEMU reply")

    def start(self, *, set_request=True):
        require(self.packet("?").startswith("T05"), "guest did not start halted")
        self.packet("qSupported:xmlRegisters=i386")
        require("aarch64" in self.packet("qXfer:features:read:target.xml:0,fff"), "wrong CPU")
        xml = ""
        while len(xml) < 65536:
            part = self.packet(f"qXfer:features:read:system-registers.xml:{len(xml):x},f00")
            require(part.startswith(("m", "l")) and len(part) > 1, "invalid register list")
            xml += part[1:]
            if part.startswith("l"):
                break
        self.regs = {r.get("name"): int(r.get("regnum")) for r in ET.fromstring(xml).iter("reg")}
        if set_request:
            require(self.packet("P0=" + struct.pack("<Q", EFI + 0x30000).hex()) == "OK", "EFI x0")

    def reg(self, name):
        if name == "SCTLR_EL1" and name not in self.regs:
            name = "SCTLR"  # QEMU 8.2
        index = self.regs[name] if isinstance(name, str) else name
        raw = bytes.fromhex(self.packet(f"p{index:x}"))
        require(len(raw) == 8, f"missing register {name}")
        return int.from_bytes(raw, "little")

    def read(self, address, size):
        raw = bytes.fromhex(self.packet(f"m{address:x},{size:x}"))
        require(len(raw) == size, "short memory read")
        return raw

    def run_to(self, pc):
        bp = f"1,{pc:x},4"
        require(self.packet("Z" + bp) == "OK", "cannot set breakpoint")
        require(self.packet("c").startswith("T05") and self.reg(32) == pc, "unexpected stop")
        require(self.packet("z" + bp) == "OK", "cannot remove breakpoint")

    def watch_registrations(self, symbols):
        # Hardware execution breakpoints remain armed until the guest exits.
        # An earlier stop must fail run_to, even if a slot would later be cleared.
        for name in ("_img4_interface_register", "_amfi_interface_register"):
            require(self.packet(f"Z1,{symbols[name]:x},4") == "OK", "cannot monitor registration")


def walk(read, root, va):
    # 39-bit region, 16 KiB granule, 8 first-level slots and 2048 block slots.
    table, = struct.unpack("<Q", read(root + 8 * ((va >> 36) & 7), 8))
    require(table & 0x3fff == 3, "invalid L1 table")
    block, = struct.unpack("<Q", read((table & 0xffffffffc000) + 8 * ((va >> 25) & 2047), 8))
    require(block & 0x401 == 0x401 and not block & 2, "missing or inaccessible L2 block")
    return (block & 0xfffffe000000) | (va & 0x1ffffff)


def exercise(cpu, symbols, switch, size, *, m12=False):
    live = symbols["_umi26_live"]
    target = symbols["_arm_init"]
    stack = symbols["_intstack_top"]
    cpu.start(set_request=not m12)
    if m12:
        # M12 uses literal addresses in the real secondary entry. Observe
        # the first Mach-O instruction directly instead of an EFI flag.
        cpu.run_to(symbols["__start"] - BASE + PHYS)
        require(cpu.reg(0) == ARGS and not cpu.reg("SCTLR_EL1") & 1,
                "M12 secondary did not hand off physical boot_args")
    if "_img4_interface_register" in symbols:
        cpu.watch_registrations(symbols)
    cpu.run_to(switch)
    if not m12:
        require(cpu.read(EFI + 0x2c200, 8) == struct.pack("<Q", 1), "EFI arrival failed")
    require(cpu.reg(20) == ARGS, "boot_args failed")
    length = channel_bytes(symbols)
    check_channel(cpu.read(live - BASE + PHYS, length), live, 1)
    tcr = cpu.reg("TCR_EL1")
    require(not cpu.reg("SCTLR_EL1") & 1 and (tcr & 0xc03fc03f) == 0x40198019,
            "expected MMU off and 16K/39-bit regions")
    root = symbols["_bootstrap_pagetables"] - BASE + PHYS
    for i, addresses in enumerate(((switch, live - BASE + PHYS),
                                   (target, stack - 8, live, BASE + ARGS - PHYS, BASE + TREE - PHYS))):
        ttbr = cpu.reg(f"TTBR{i}_EL1") & 0xffffffffffff
        require(ttbr == root + i * 16384, "unexpected bootstrap root")
        for address in addresses:
            expected = address - BASE + PHYS if i else address
            require(walk(cpu.read, ttbr, address) == expected, "wrong physical destination")
    cpu.run_to(target)
    require(cpu.reg("SCTLR_EL1") & 1 and cpu.reg(0) == BASE + ARGS - PHYS
            and cpu.reg(31) == stack, "MMU, virtual boot_args or stack failed")
    check_channel(cpu.read(live, length), live, 2)
    require(cpu.packet("s").startswith("T05") and cpu.reg(32) == target + 4,
            "first virtual instruction failed")
    cpu.run_to(symbols["_PE_init_platform"])
    require(cpu.reg(0) == 0 and cpu.read(cpu.reg(1), 1152) ==
            cpu.read(BASE + ARGS - PHYS, 1152), "boot argument copy mismatch")
    dt, length_dt = struct.unpack("<QI", cpu.read(cpu.reg(1) + 96, 12))
    require(dt == BASE + TREE - PHYS and 0 < length_dt <= ARGS - TREE and
            cpu.read(dt + 44, 12) == b"device-tree\0", "wrong guest device tree")
    cpu.run_to(symbols["_ml_parse_cpu_topology"])
    require(cpu.reg("CNTFRQ_EL0") == 19200000, "wrong simulated timer frequency")
    cpu.run_to(symbols["_arm_vm_init"])
    vm_return = cpu.reg(30)
    cpu.run_to(symbols["_ml_enable_monitor"])
    final = cpu.reg("TTBR1_EL1") & 0xfffffffffffe
    require(final != root + 16384 and final % 16384 == 0 and
            ARGS < final < PHYS + size and
            cpu.read(symbols["_cpu_ttep"], 8) == struct.pack("<Q", final),
            "kernel did not install its own translation root")
    cpu.run_to(symbols["_sart_bootstrap"])
    check_channel(cpu.read(live, length), live, 3)
    cpu.run_to(vm_return)
    require(cpu.reg("TTBR1_EL1") & 0xfffffffffffe == final, "unexpected root change")
    check_channel(cpu.read(live, length), live, 4)
    # The CPU-only profile must stop before GIC MMIO.
    cpu.run_to(symbols["_pe_init_fiq"])
    if STORAGE in symbols:
        check_storage(cpu, symbols)


def exercise_irq(cpu, symbols):
    def count():
        return int.from_bytes(cpu.read(symbols["_umi26_irq_count"], 8), "little")

    cpu.run_to(cpu.reg(30))
    require(cpu.read(symbols["_umi26_irq_stage"], 4) == struct.pack("<I", 5), "GIC not ready")
    live = symbols["_umi26_live"]
    length = channel_bytes(symbols)
    check_channel(cpu.read(live, length), live, 5)
    cpu.run_to(symbols["_umi26_irq_selftest"])
    for i in range(3):
        cpu.run_to(symbols["_sleh_irq"])
        cpu.run_to(symbols["_umi26_handle_irq"])
        resume = cpu.reg(30)
        cpu.run_to(symbols["_rtclock_intr"])
        require(count() == i, "early or duplicate timer completion")
        cpu.run_to(resume)
        require(count() == i + 1, "timer handler did not finish")
    cpu.run_to(symbols["_kernel_bootstrap"])
    require(count() == 3, "unexpected additional interrupt")
    check_channel(cpu.read(live, length), live, 5)
    if "_minicrypto_init" in symbols:
        slots = probe_umi_rng.exercise_provider(cpu, symbols)
        if STORAGE in symbols:
            check_storage(cpu, symbols)
        raw = cpu.read(live, length)
        check_channel(raw, live, 6)
        require(raw[217:233] == b"UMI: RNG ready \n", "missing RNG progress record")
        check_trust(raw, slots)
        return
    # Provider-free baseline. Stop before the first consumer dereferences it.
    cpu.run_to(symbols["_crypto_random_kmem_ctx_size"])
    require(cpu.read(symbols["_g_crypto_funcs"], 8) == bytes(8),
            "random provider state changed, review the next safe stop")


def probe(path, nm, qemu, size, code, virt=False, rng=False, trust=False):
    require(not trust or (virt and rng), "trust diagnostics require --virt-irq and --check-rng")
    require(not rng or virt, "the RNG runtime check requires --virt-irq")
    needed = {"__start", "_start_first_cpu", "_umi26_live", "_arm_init", "_intstack_top",
              "_bootstrap_pagetables", "_PE_init_platform", "_ml_parse_cpu_topology",
              "_arm_vm_init", "_ml_enable_monitor", "_sart_bootstrap", "_cpu_ttep",
              "_pe_init_fiq", "_umi26_irq_stage", "_umi26_handle_irq", "_umi26_irq_count"}
    if virt:
        needed.update({"_umi26_irq_selftest", "_sleh_irq", "_rtclock_intr",
                       "_kernel_bootstrap", "_crypto_random_kmem_ctx_size", "_g_crypto_funcs"})
    if rng:
        needed.update(probe_umi_rng.SYMBOLS)
    if trust:
        needed.update({"_umi26_trust_sample", "_img4_interface_register", "_amfi_interface_register"})
        needed.update(STORAGE_FIELDS)
    symbols = {}
    lines = subprocess.check_output([nm, path], text=True).splitlines()
    if any(line.split()[-1:] == [STORAGE] for line in lines):
        needed.update(STORAGE_FIELDS)
    for line in lines:
        fields = line.split()
        if fields[-1:] == ["_umi26_paired_off"]:
            raise ValueError("paired kernel requires probe_paired.py")
        if len(fields) == 3 and fields[2] == "_umi26_trust_sample":
            needed.add(fields[2])
        if not virt and len(fields) == 3 and fields[2] == "_umi26_irq_selftest":
            raise ValueError("virt-only kernel requires --virt-irq")
        if virt and not rng and len(fields) == 3 and fields[2] == "_minicrypto_init":
            raise ValueError("provider build requires --check-rng")
        if len(fields) == 3 and fields[2] in needed:
            require(fields[2] not in symbols, "duplicate symbol")
            symbols[fields[2]] = int(fields[0], 16)
    require(symbols.keys() == needed, "missing startup symbol")
    ram, efi, switch = prepare(path.read_bytes(), symbols, size, code, virt)
    with guest_session(qemu, ram, efi, size, virt) as guest:
        exercise(guest, symbols, switch, size)
        if virt:
            exercise_irq(guest, symbols)
    describe_run(path, size, symbols, virt, rng)


def guest_args(qemu, size, virt, supervisor=None, *, m12=False):
    require(not m12 or (not virt and supervisor is None), "M12 secondary requires a CPU-only guest")
    require(supervisor is None or virt, "paired test requires virt")
    machine = "virt,gic-version=3" if virt else "none"
    model = ("cortex-a76,cntfrq=19200000" if virt else
             "cortex-a76,mp-affinity=1792,cntfrq=19200000,has_el3=off,has_el2=off")
    args = [qemu, "-machine", machine, "-cpu", model,
            "-accel", "tcg", "-m", f"{(size + PHYS) >> 20}M",
            "-nodefaults", "-display", "none", "-nic", "none",
            "-device", f"loader,file=kernel,addr={LOAD:#x},force-raw=on",
            "-device", f"loader,file=entry,addr={EFI:#x},force-raw=on",
            "-device", f"loader,addr={supervisor or EFI + (0x2800 if m12 else 0x1240):#x},cpu-num=0"]
    if supervisor is not None:
        args.extend(["-smp", "8,clusters=8,cores=1,threads=1"])
    return args


@contextmanager
def guest_session(qemu, ram, efi, size, virt, *, supervisor=None, m12=False, gic_fixture=None):
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        (directory / "kernel").write_bytes(ram)
        (directory / "entry").write_bytes(efi)
        args = guest_args(qemu, size, virt, supervisor, m12=m12)
        if gic_fixture is not None:
            require(m12 and not virt and len(gic_fixture) == 0x160000, "unexpected UMI fixture")
            (directory / "sample").write_bytes(gic_fixture)
            args.extend(["-device", "loader,file=sample,addr=0x17a00000,force-raw=on"])
        args.extend(["-S", "-chardev", "socket,path=cpu.sock,server=on,wait=off,id=cpu",
                     "-gdb", "chardev:cpu"])
        with subprocess.Popen(args, cwd=tmp, stdin=subprocess.DEVNULL) as proc:
            try:
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(5)
                    for _ in range(500):
                        try:
                            sock.connect(str(directory / "cpu.sock"))
                            break
                        except (FileNotFoundError, ConnectionRefusedError):
                            require(proc.poll() is None, "QEMU failed to start")
                            time.sleep(.01)
                    else:
                        raise TimeoutError("guest not ready")
                    guest = Guest(sock)
                    with guest.stream:
                        yield guest
            finally:
                proc.kill()


def describe_run(path, size, symbols, virt, rng):
    result = ("virt only, GIC ready, 3 timer IRQs through rtclock_intr, kernel_bootstrap, "
              "stopped at crypto_random_kmem_ctx_size" if virt else
              "UMI layout, heartbeat 1 -> 4, stopped before GIC MMIO")
    if rng:
        result = ("virt only, 3 timer IRQs, provider self-tests and registration, kmem request, "
                  "heartbeat queued, stopped at trust cache entry (Image4 and AMFI absent)")
    storage = ", 64-byte mutable runtime checked" if STORAGE in symbols else ""
    print(f"PASS {path.name} {size >> 20} MiB: EFI entry, 16K, kernel TTBR1{storage}, {result}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--loader", type=Path, required=True)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    parser.add_argument("--virt-irq", action="store_true", help="requires the separate virt test build")
    parser.add_argument("--check-rng", action="store_true", help="verify the common provider in virt")
    parser.add_argument("--check-trust", action="store_true",
                        help="require two registration snapshots and log agreement; exit 3 if blocked")
    opts = parser.parse_args()
    entry = secondary_code(opts.loader.read_bytes())
    for filename in ("direct.macho", "combined.macho"):
        for mib in (2047, 6335):
            probe(opts.directory / filename, opts.nm, opts.qemu, mib << 20, entry,
                  opts.virt_irq, opts.check_rng, opts.check_trust)
    if opts.check_trust:
        print("BLOCKED: Image4 and AMFI unregistered. No signature verification performed.")
        raise SystemExit(3)
