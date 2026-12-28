"""Run a pinned EFI handoff and real XNU bootstrap in a CPU-only QEMU guest."""
import argparse
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

if __package__:
    from .ram_guest_tree import guest_tree
    from .probe_ram_entry import BASE, inspect, secondary_code
else:
    from ram_guest_tree import guest_tree
    from probe_ram_entry import BASE, inspect, secondary_code

PHYS = 0x100000000  # Test window above the display and payload reservations
EFI = PHYS + 0x2000000
LOAD = PHYS + 0x3000000
ARGS = PHYS + 0x4000000 - 0x4000
TREE = ARGS - 0x10000
MAGIC = b"XNULIVE!"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def prepare(data, symbols, size, code):
    pc, entry = inspect(data, symbols)
    ram = bytearray(ARGS + 0x4000 - LOAD)
    offset = 32
    live = symbols["_umi26_live"]
    backed = False
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, n = struct.unpack_from("<II", data, offset)
        if cmd == 25:
            name, va, span, off, length, _, prot = struct.unpack_from("<16s4QII", data, offset + 8)
            start = va - BASE + PHYS - LOAD
            if span:
                require(0 <= start <= TREE - LOAD - span, "segment outside simulated kernel window")
                ram[start:start + length] = data[off:off + length]
                if va <= live and live + 218 <= va + length:
                    backed = name.rstrip(b"\0") == b"__DATA" and prot == 3
        offset += n
    location = live - BASE + PHYS - LOAD
    require(backed and live % 64 == 0 and ram.count(MAGIC) == 1
            and ram.find(MAGIC) == location, "missing, ambiguous or misplaced heartbeat")
    check_channel(ram[location:location + 218], live, 0)
    tree = guest_tree(PHYS, size)
    require(len(tree) <= ARGS - TREE, "tree exceeds reservation")
    ram[TREE - LOAD:TREE - LOAD + len(tree)] = tree
    struct.pack_into("<HHIQQQQ", ram, ARGS - LOAD, 2, 2, 0, BASE, PHYS, size, ARGS + 16384)
    struct.pack_into("<6Q", ram, ARGS - LOAD + 40, 0x9c000000, 0, 4320, 1080, 2340, 32)
    struct.pack_into("<QI1024s", ram, ARGS - LOAD + 96, BASE + TREE - PHYS, len(tree),
                     b"bootcpu=7 cpus=1")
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
    fields = struct.unpack_from("<12Q", raw)
    require(fields == (int.from_bytes(MAGIC, "little"), stage, live + 137, live + 128,
                       live + 132, live + 136, 80, 0, 0, 0, 0x324556494c554e58, 0),
            "unexpected loader pointers or heartbeat")
    require(struct.unpack_from("<IIB", raw, 128) == (16 * stage, 0, 0)
            and all(raw[137 + i * 16:153 + i * 16].endswith(b"\n") for i in range(5)),
            "invalid progress log")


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

    def start(self):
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


def walk(read, root, va):
    # 39-bit region, 16 KiB granule, 8 first-level slots and 2048 block slots.
    table, = struct.unpack("<Q", read(root + 8 * ((va >> 36) & 7), 8))
    require(table & 0x3fff == 3, "invalid L1 table")
    block, = struct.unpack("<Q", read((table & 0xffffffffc000) + 8 * ((va >> 25) & 2047), 8))
    require(block & 0x401 == 0x401 and not block & 2, "missing or inaccessible L2 block")
    return (block & 0xfffffe000000) | (va & 0x1ffffff)


def exercise(cpu, symbols, switch, size):
    live = symbols["_umi26_live"]
    target = symbols["_arm_init"]
    stack = symbols["_intstack_top"]
    cpu.start()
    cpu.run_to(switch)
    require(cpu.read(EFI + 0x2c200, 8) == struct.pack("<Q", 1) and cpu.reg(20) == ARGS,
            "EFI arrival or boot_args failed")
    check_channel(cpu.read(live - BASE + PHYS, 218), live, 1)
    tcr = cpu.reg("TCR_EL1")
    require(not cpu.reg("SCTLR_EL1") & 1 and (tcr & 0xc03fc03f) == 0x40198019,
            "expected MMU off and 16K/39-bit regions")
    root = symbols["_bootstrap_pagetables"] - BASE + PHYS
    for i, addresses in enumerate(((switch, live - BASE + PHYS),
                                   (target, stack - 8, live, BASE + ARGS - PHYS))):
        ttbr = cpu.reg(f"TTBR{i}_EL1") & 0xffffffffffff
        require(ttbr == root + i * 16384, "unexpected bootstrap root")
        for address in addresses:
            expected = address - BASE + PHYS if i else address
            require(walk(cpu.read, ttbr, address) == expected, "wrong physical destination")
    cpu.run_to(target)
    require(cpu.reg("SCTLR_EL1") & 1 and cpu.reg(0) == BASE + ARGS - PHYS
            and cpu.reg(31) == stack, "MMU, virtual boot_args or stack failed")
    check_channel(cpu.read(live, 218), live, 2)
    require(cpu.packet("s").startswith("T05") and cpu.reg(32) == target + 4,
            "first virtual instruction failed")
    cpu.run_to(symbols["_PE_init_platform"])
    require(cpu.reg(0) == 0 and cpu.read(cpu.reg(1), 1152) ==
            cpu.read(BASE + ARGS - PHYS, 1152), "boot argument copy mismatch")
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
    check_channel(cpu.read(live, 218), live, 3)
    cpu.run_to(vm_return)
    require(cpu.reg("TTBR1_EL1") & 0xfffffffffffe == final, "unexpected root change")
    check_channel(cpu.read(live, 218), live, 4)
    # No SM8250 interrupt controller on this model. Stop BEFORE accessing it.
    cpu.run_to(symbols["_pe_init_fiq"])


def probe(path, nm, qemu, size, code):
    needed = {"__start", "_start_first_cpu", "_umi26_live", "_arm_init", "_intstack_top",
              "_bootstrap_pagetables", "_PE_init_platform", "_ml_parse_cpu_topology",
              "_arm_vm_init", "_ml_enable_monitor", "_sart_bootstrap", "_cpu_ttep",
              "_pe_init_fiq"}
    symbols = {}
    for line in subprocess.check_output([nm, path], text=True).splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[2] in needed:
            require(fields[2] not in symbols, "duplicate symbol")
            symbols[fields[2]] = int(fields[0], 16)
    require(symbols.keys() == needed, "missing startup symbol")
    ram, efi, switch = prepare(path.read_bytes(), symbols, size, code)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        (directory / "kernel").write_bytes(ram)
        (directory / "entry").write_bytes(efi)
        args = [qemu, "-S", "-machine", "none", "-cpu",
                "cortex-a76,mp-affinity=1792,cntfrq=19200000,has_el3=off,has_el2=off",
                "-accel", "tcg", "-m", f"{(size + PHYS) >> 20}M",
                "-nodefaults", "-display", "none", "-nic", "none",
                "-chardev", "socket,path=cpu.sock,server=on,wait=off,id=cpu", "-gdb", "chardev:cpu",
                "-device", f"loader,file=kernel,addr={LOAD:#x},force-raw=on",
                "-device", f"loader,file=entry,addr={EFI:#x},force-raw=on",
                "-device", f"loader,addr={EFI + 0x1240:#x},cpu-num=0"]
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
                        exercise(guest, symbols, switch, size)
            finally:
                proc.kill()
    print(f"PASS {path.name} {size >> 20} MiB: EFI entry, 16K bootstrap and kernel TTBR1, "
          "heartbeat 1 -> 4, arm_vm_init returned, stopped at pe_init_fiq")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--loader", type=Path, required=True)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    opts = parser.parse_args()
    entry = secondary_code(opts.loader.read_bytes())
    for filename in ("direct.macho", "combined.macho"):
        for mib in (2047, 6335):
            probe(opts.directory / filename, opts.nm, opts.qemu, mib << 20, entry)
