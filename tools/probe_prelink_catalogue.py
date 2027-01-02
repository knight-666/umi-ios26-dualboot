"""Exercise XNU's prelink catalogue and observe its real early security loader.

Only a fixed codeless, non-security descriptor is linked. No arbitrary XML,
code, device images or initializers are accepted. Run on trusted local
virt-irq diagnostic inputs only. Exit 3 means normal startup is still blocked.
"""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

if __package__:
    from . import probe_bsd_boot as boot
    from .link_umi_core import linker_options
    from .ram_executable import standalone
else:
    import probe_bsd_boot as boot
    from link_umi_core import linker_options
    from ram_executable import standalone

mm = boot.mm
require = mm.require
KCID = bytes(range(16))
CATALOGUE = (
    b"<dict><key>_PrelinkKCID</key><data>AAECAwQFBgcICQoLDA0ODw==</data>"
    b"<key>_PrelinkInfoDictionary</key><array><dict>"
    b"<key>CFBundleIdentifier</key><string>org.umi26.catalogue</string>"
    b"<key>CFBundleVersion</key><string>1.0</string>"
    b"<key>CFBundlePackageType</key><string>KEXT</string>"
    b"<key>_PrelinkBundlePath</key><string>/UMI26.kext</string>"
    b"</dict></array></dict>\0"
)
CASES = {"baseline": b"", "codeless": CATALOGUE,
         "missing-id": CATALOGUE.replace(b"CFBundleIdentifier", b"XXBundleIdentifier")}
KLD = "__ZN12KLDBootstrap"
KEXT = "__ZN6OSKext"
BOOTER = KLD + "20readBooterExtensionsEv"
PRELINK = KLD + "23readPrelinkedExtensionsEP14mach_header_647kc_kind"
COLLECTION = KEXT + "26addKextsFromKextCollectionEP14mach_header_64P12OSDictionaryPKc"
WRAPPER = COLLECTION + "R11OSSharedPtrI6OSDataE7kc_kind"
ADD = COLLECTION + "PP6OSData7kc_kind"
INIT = KEXT + "25initWithPrelinkedInfoDictEP12OSDictionaryb7kc_kind"
INFO = KEXT + "24setInfoDictionaryAndPathEP12OSDictionaryP8OSString"
REGISTER = KEXT + "18registerIdentifierEv"
COPY = KEXT + "9copyKextsEv"
CALLBACK = "__ZL31bootstrapLoadSecurityExtensionsv"
SCAN = KLD + "22loadSecurityExtensionsEv"
RECORD = "__ZL32bootstrapRecordStartupExtensionsv"
EXTENSIONS = ("_PE_init_iokit", "_OSlibkernInit", "_OSRuntimeInitializeCPP", RECORD,
              KLD + "21readStartupExtensionsEv")
EXTERNAL = (KLD + "28loadKernelExternalComponentsEv", COPY, KLD + "24readBuiltinPersonalitiesEv")
MAC = ("_mac_policy_initmach", CALLBACK, SCAN, COPY)
RETURNS = (WRAPPER, ADD, INIT, INFO, REGISTER)
WATCH = set(EXTENSIONS + EXTERNAL + MAC + RETURNS + (
    BOOTER, PRELINK, "_mac_policy_initbsd", "_mac_policy_register",
    "_amfi_core_entitlements_register", KEXT + "5startEb",
    KEXT + "22loadKextWithIdentifierEPKcbbhhP7OSArray",
    KLD + "24loadKernelComponentKextsEv"))
SLOTS = ("_mac_late", "_load_security_extensions_function", "_libCoreEntitlements",
         "_kernelcache_uuid_valid", "_kernelcache_uuid")


def sequence(case):
    require(case in CASES, "unknown catalogue")
    branch = [BOOTER]
    if case != "baseline":
        branch = [PRELINK, WRAPPER, ADD, INIT, INFO, "return " + INFO]
        if case == "codeless":
            branch += [REGISTER, "return " + REGISTER]
        branch += ["return " + name for name in (INIT, ADD, WRAPPER)]
    split = boot.EXPECTED.index("_umi26_trust_sample")
    return (*boot.EXPECTED[:split], *EXTENSIONS, *branch, *EXTERNAL,
            boot.EXPECTED[split], *MAC, *boot.EXPECTED[split+1:])


class Monitor:
    points = WATCH

    def __init__(self, case):
        self.case = case
        self.sequence = sequence(case)
        self.pending = []
        self.active = False

    def check(self, cpu, syms, name, points):
        def read(key, size=8):
            return int.from_bytes(cpu.read(syms[key], size), "little")

        if name == "_kernel_bootstrap_thread":
            self.active = True
        if not self.active:
            return
        late = name in ("_trust_cache_runtime_init", "_panic")
        before = name in ("_kernel_bootstrap_thread", *EXTENSIONS[:3])
        require(read("_mac_late", 4) == int(late), "unexpected MAC initialization phase")
        require(read("_load_security_extensions_function") == (0 if before else syms[CALLBACK]),
                "unexpected security extension callback")
        require(not read("_libCoreEntitlements") and not read("_amfi") and not read("_img4if"),
                "trust provider state changed")
        if name in ("_umi26_trust_sample", SCAN, "_panic"):
            installed = self.case != "baseline"
            require(read("_kernelcache_uuid_valid", 4) == int(installed) and
                    cpu.read(syms["_kernelcache_uuid"], 16) == (KCID if installed else bytes(16)),
                    "collection identity mismatch")
        if name in RETURNS:
            pc = cpu.reg(30)
            require(mm.BASE + mm.LOAD - mm.PHYS <= pc < mm.BASE + mm.TREE - mm.PHYS
                    and not pc % 4 and pc not in points and all(p != pc for _, p in self.pending),
                    "invalid catalogue return site")
            require(cpu.packet(f"Z1,{pc:x},4") == "OK", "cannot monitor return")
            self.pending.append((name, pc))
        if name == "_panic":
            require(not self.pending, "incomplete registration evidence")

    def returned(self, cpu, event):
        require(self.pending, "unexpected return")
        name, pc = self.pending.pop()
        require(event == "return " + name and cpu.reg(32) == pc, "wrong catalogue return")
        # XNU accepts the outer dictionary even if an individual entry fails.
        expected = int(not (self.case == "missing-id" and name in (INFO, INIT)))
        require(cpu.reg(0) & 0xffffffff == expected, "unexpected catalogue result")
        require(cpu.packet(f"z1,{pc:x},4") == "OK", "cannot retire return breakpoint")


def check_catalogue(data, case):
    """After Mach-O validation, allow exactly one known __info and no kext code."""
    expected = CASES[case]
    pos, seen = 32, set()
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, n = struct.unpack_from("<II", data, pos)
        if cmd == 25:
            name, va, span, off, size, maximum, prot, count = struct.unpack_from("<16s4Q3I", data, pos+8)
            name = name.rstrip(b"\0")
            if name.startswith((b"__PLK_", b"__PRELINK_")):
                require(name not in seen, "duplicate prelink segment")
                seen.add(name)
                if name == b"__PRELINK_INFO":
                    require(count == 1 and not (maximum | prot) & 4, "unexpected catalogue layout")
                    sec, parent, addr, length, offset = struct.unpack_from("<16s16sQQI", data, pos+72)
                    require(sec.rstrip(b"\0") == b"__info" and parent.rstrip(b"\0") == name and
                            addr == va and length == len(expected) and (not expected or off == offset)
                            and size == span == (16384 if expected else 0) and
                            data[off:off+size] == expected.ljust(size, b"\0"), "unexpected catalogue data")
                else:
                    require(span == size == 0, "unexpected extension payload")
        pos += n
    require(b"__PRELINK_INFO" in seen and len(seen) == 7, "missing prelink placeholders")


def probe(path, case, code, nm, qemu):
    lines = subprocess.check_output([nm, path], text=True).splitlines()
    syms, end = boot.symbols_from(lines, WATCH.union(SLOTS))
    data = path.read_bytes()
    for mib in (2047, 6335):
        size = mib << 20
        ram, efi, _ = mm.prepare(data, syms, size, code, virt=True)
        check_catalogue(data, case)
        with mm.guest_session(qemu, ram, efi, size, True) as cpu:
            seen = boot.observe(cpu, syms, end, ram, monitor=Monitor(case))
        print(f"OBSERVED {case} {path.name} {mib} MiB: prelink={seen.count(PRELINK)} "
              f"registered={seen.count(REGISTER)} security_scan={seen.count(SCAN)} "
              "MAC late=1, Image4/AMFI absent, no BSD", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="local RELEASE_ARM64_UMI directory")
    parser.add_argument("report", type=Path, help="trusted virt-irq report with original objects")
    parser.add_argument("--ld", required=True)
    parser.add_argument("--loader", type=Path, required=True)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    args = parser.parse_args()
    build, report = args.build.resolve(), args.report.resolve()
    code = mm.secondary_code(args.loader.read_bytes())
    for case, content in CASES.items():
        with tempfile.TemporaryDirectory() as tmp:
            directory = report
            if content:
                directory = Path(tmp).resolve()
                metadata = directory / "catalogue.xml"
                metadata.write_bytes(content)
                flags = linker_options(build)
                idx = flags.index("__PRELINK_INFO")
                require(flags.count("__PRELINK_INFO") == 1 and
                        flags[idx-1:idx+3] == ["-sectcreate", "__PRELINK_INFO", "__info", "/dev/null"],
                        "expected the empty standalone catalogue")
                flags[idx+2] = str(metadata)
                standalone([args.ld, "-arch", "arm64"], args.nm, build, directory, flags,
                           report / "objects.list", report / "umi-core.o")
            for name in ("direct.macho", "combined.macho"):
                probe(directory / "standalone" / name, case, code, args.nm, args.qemu)
    print("BLOCKED: codeless catalogue only. No security extension or user process started.")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
