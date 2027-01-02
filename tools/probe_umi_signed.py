"""Run a fixed, signed test record and read-only v4 queries in disposable QEMU.

No Apple trust cache is installed or exported. No Image4 manifest, issuer
credentials, service registration, or executable launch is involved.
"""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import uuid

if __package__:
    from . import build_init_fixture as fixture, probe_bsd_boot as boot, probe_umi_heap as heap
else:
    import build_init_fixture as fixture
    import probe_bsd_boot as boot
    import probe_umi_heap as heap

mm = boot.mm
require = mm.require
ARCHIVE = ("40904ada5c7ee4f7741733e38b69a30a4b0561cbffba5ffe7c2dce16136d5402"
           "51ec0d9056ff606510d3b5b708fb8a40db7e0870d4a0b2dc17ba2bfb880f8965")
SOURCES = ("monocypher.h", "monocypher.c", "optional/monocypher-ed25519.h",
           "optional/monocypher-ed25519.c")
DOMAIN = b"UMI26-TC4-TEST01"
START, VERIFY = "_umi26_signed_probe", "_umi26_verify_sample"
SIGNATURE = "_crypto_ed25519_check"
QUERY, LOOKUP = "_umi26_lab_query", "_umi26_lab_check_uuid"
TOKEN, UUID = "_umi26_lab_query_uuid", "_umi26_lab_get_uuid"
RESULT = "_umi26_signed_result"
ATTRS = tuple("_lab_queryGet" + field for field in ("HashType", "Flags", "ConstraintCategory", "Capabilities"))


def sample_data(program):
    """Build memory-only Ed25519 self-test inputs, restricted to our own program."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    fixture.inspect_program(program)
    digest = hashlib.sha256(program[49576:]).digest()
    identifier = uuid.uuid4().bytes
    message = (DOMAIN + hashlib.sha256(program).digest() + digest +
               struct.pack("<I16sI20s4B", 2, identifier, 1, digest[:20], 2, 0, 0, 0))
    require(len(message) == 128, "unexpected test envelope")
    key = Ed25519PrivateKey.generate()
    public = key.public_key()
    signature = key.sign(message)
    public.verify(signature, message)
    return {"sample_program": program, "sample_uuid": identifier, "sample_message": message,
            "sample_public_key": public.public_bytes(Encoding.Raw, PublicFormat.Raw),
            "sample_signature": signature,
            "other_signature": Ed25519PrivateKey.generate().sign(message),
            "malformed_signature": key.sign(message[:-1] + b"\x01")}


def lab_payload(samples):
    """Encode only the uncompressed lab IM4P subset. No manifest or trust grant."""
    from pyasn1.codec.der import encoder
    from pyasn1.type import char, univ
    message = samples["sample_message"]
    require(len(message) == 128 and message.startswith(DOMAIN), "expected lab record")
    fields = univ.Sequence()
    for pos, text in enumerate(("IM4P", "umil", "UMI26 LAB")):
        fields.setComponentByPosition(pos, char.IA5String(text))
    fields.setComponentByPosition(3, univ.OctetString(message[80:]))
    result = encoder.encode(fields)
    require(len(result) == 75 and result[27:] == message[80:], "unexpected lab DER encoding")
    return result


def read_program(disk):
    fixture.inspect_disk(disk)
    with disk.open("rb") as stream:
        container = fixture.Container(stream, 4194304)
        container.report()
        return container.read_file("/sbin/umi-init")


def library(archive, tmp):
    with archive.open("rb") as stream:
        data = stream.read((8 << 20) + 1)
    require(len(data) <= 8 << 20 and hashlib.sha512(data).hexdigest() == ARCHIVE,
            "expected original Monocypher 4.0.3 release archive")
    import io
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for name in SOURCES:
            member = tar.getmember("monocypher-4.0.3/src/" + name)
            require(member.isfile(), "unexpected library input")
            (tmp / Path(name).name).write_bytes(tar.extractfile(member).read())
    objects = []
    for source in ("monocypher.c", "monocypher-ed25519.c"):
        out = tmp / Path(source).with_suffix(".o")
        subprocess.run(["clang", "--target=arm64-apple-ios26.0", "-ffreestanding", "-fno-builtin",
                        "-mgeneral-regs-only", "-march=armv8.2-a", "-O2", "-c", source, "-o", out],
                       cwd=tmp, check=True)
        objects.append(out)
    return objects


def build(tree, report, tmp, ld, nm, disk, archive):
    samples = sample_data(read_program(disk))
    samples["sample_payload"] = lab_payload(samples)
    (tmp / "umi_im4p.h").write_bytes((heap.ROOT / "tests/umi_im4p.h").read_bytes())
    objects = library(archive, tmp)
    with (tmp / "lab_samples.h").open("x", encoding="ascii") as header:
        for name, data in samples.items():
            header.write(f"static const uint8_t {name}[] = {{\n")
            for start in range(0, len(data), 32):
                header.write(",".join(map(str, data[start:start+32])) + ",\n")
            header.write("};\n")
    source = tmp / "umi_signed_query.c"
    source.write_bytes((heap.ROOT / "tests" / source.name).read_bytes())
    (tmp / "umi26_trust_abi.h").write_bytes((heap.ROOT / "kernel/umi26_trust_abi.h").read_bytes())
    heap.compile_component(tmp, source, tree, tmp, "kern_trustcache", virt=True)
    probe = tmp / "umi_signed_query.o"
    imports = heap.names(nm, probe, "-guj")
    require(SIGNATURE in imports and imports <= (heap.NEW |
            {SIGNATURE, GATE, "_SHA256_Init", "_SHA256_Update", "_SHA256_Final",
             "___stack_chk_guard", "___stack_chk_fail", "_bzero", "_memcmp", "_memmove", "_memcpy", "_memset"}), "unexpected probe dependency")
    heap.link_virt(tree / "BUILD/obj/RELEASE_ARM64_UMI", report, tmp, ld, nm, [probe, *objects])


EXTRACT, CONSTRUCT = "_umi26_lab_extract", "_umi26_lab_construct"
MODULE, CAPS = "_umi26_lab_get_module", "_umi26_lab_caps"
MATCH, TYPE = "_umi26_lab_match", "_lab_queryGetTCType"
# The last five malformed payloads have correct DER and invalid module fields.
PRECHECK = ((EXTRACT, CONSTRUCT, MATCH, MODULE, CAPS, MODULE, EXTRACT, MODULE, CAPS, EXTRACT)
            + (EXTRACT,) * 7 + (EXTRACT, CONSTRUCT) * 5)
BIND = (EXTRACT, CONSTRUCT, MATCH, MODULE) * 2
GATE = "_load_trust_cache_with_type"
TYPES = (0, 1, 2, 255)
COUNTS = ("_num_static_trust_caches", "_num_engineering_trust_caches")
REJECTIONS = (GATE, "return gate") * len(TYPES)


class Monitor:
    events = (START, *PRECHECK, QUERY) + (VERIFY, SIGNATURE) * 7 + (
        QUERY, VERIFY, SIGNATURE, VERIFY, *BIND, *REJECTIONS, QUERY, TYPE, QUERY, TOKEN, TOKEN, LOOKUP, UUID,
        LOOKUP, *ATTRS, TYPE, TOKEN)
    points = (set(events) - {"return gate"}) | {
        "_amfi_core_entitlements_register", "_mac_policy_register", "_xnu_load_trust_cache"}
    split = boot.EXPECTED.index("_umi26_trust_sample")
    sequence = boot.EXPECTED[:split] + events + boot.EXPECTED[split:]

    def __init__(self):
        self.calls = 0
        self.pending = None

    def returned(self, cpu, event):
        require(event == "return gate" and self.pending and cpu.reg(32) == self.pending and
                (cpu.reg(0) & 0xffffffff) == 4, "expected KERN_INVALID_ARGUMENT")
        require(cpu.packet(f"z1,{self.pending:x},4") == "OK", "cannot remove return watch")
        self.pending = None
        self.calls += 1

    def check(self, cpu, syms, name, points):
        if name == GATE:
            require(self.pending is None and self.calls < len(TYPES) and
                    cpu.reg(0) == TYPES[self.calls] and cpu.reg(2) == 75 and cpu.reg(4) == 13 and
                    cpu.reg(5) == cpu.reg(6) == 0, "unexpected trust cache load request")
            pc = cpu.reg(30)
            require(mm.BASE + mm.LOAD - mm.PHYS <= pc < mm.BASE + mm.TREE - mm.PHYS
                    and pc % 4 == 0 and pc not in points, "unexpected type-check return")
            require(cpu.packet(f"Z1,{pc:x},4") == "OK", "cannot monitor type-check return")
            self.pending = pc
        if name in (START, "_umi26_trust_sample", "_trust_cache_runtime_init", "_panic"):
            require(self.pending is None and self.calls == (0 if name == START else len(TYPES)),
                    "missing type rejection evidence")
            require(all(cpu.read(syms[s], 4) == bytes(4) for s in COUNTS),
                    "unexpected static or engineering cache")
            result = struct.unpack("<6I", cpu.read(syms[RESULT], 24))
            require(result == ((0,)*6 if name == START else (1, 8, 1, 1, 1, 1)),
                    f"unexpected test status {result}")
            for slot in ("_img4if", "_amfi", "_libCoreEntitlements"):
                require(cpu.read(syms[slot], 8) == bytes(8), "unexpected service registration")


def run(args):
    code = mm.secondary_code(args.loader.read_bytes())
    with tempfile.TemporaryDirectory() as where:
        tmp = Path(where).resolve()
        build(args.tree.resolve(), args.report.resolve(), tmp, args.ld, args.nm, args.disk, args.archive)
        for label in ("direct", "combined"):
            path = tmp / "standalone" / (label + ".macho")
            lines = subprocess.check_output([args.nm, path], text=True).splitlines()
            syms, end = boot.symbols_from(lines, Monitor.points | {RESULT, "_libCoreEntitlements", *COUNTS})
            for mib in (2047, 6335):
                size = mib << 20
                ram, efi, _ = mm.prepare(path.read_bytes(), syms, size, code, virt=True)
                with mm.guest_session(args.qemu, ram, efi, size, True) as cpu:
                    boot.observe(cpu, syms, end, ram, monitor=Monitor())
                print(f"PASS {label} {mib} MiB: lab Ed25519, 7 negative records, "
                      "1 verified sample, IM4P subset, 13 v4 methods, 4 XNU type rejections", flush=True)
    print("BLOCKED: no Image4 or AMFI registration. No Apple signature or user launch.")
    return 3


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("disk", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--ld", required=True)
    parser.add_argument("--loader", required=True, type=Path)
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    raise SystemExit(run(parser.parse_args()))
