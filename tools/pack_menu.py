"""Pack a local UMI RAM menu and check the resulting Android v1 image offline."""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib

if __package__:
    from .build_loader import ROOT, verify_efi
else:
    from build_loader import ROOT, verify_efi

OUT = ROOT / "out/umi26-ram-04"
FD_BASE, FD_SIZE, PAYLOAD_BASE = 0x9FC00000, 0x300000, 0xF0000000
UMI_TOOLS = "devices/xiaomi-mi-10/tools"
RES = "Mu-Silicium/Resources"
PINS = {
    "mkimage.py": "187b40a673270660b544362722210d9215480b3b6d8335b550a211c0ff08ee1a",
    "bootshim.S": "26f05261fc272674c219dd38ea38c130c43ff16452b30d3916872c34720870e0",
    "mkpayload.py": "573caea75c39f58286263ae2318d901037c7cd71d61fc80c30494c309424822b",
    "mkbootimg.py": "55037fd1a6d6cd861add76c2083d5d4321373bf714acae3f6a40deb004c27d47",
    "ramdisk": "b5a2c96250612366ea272ffac6d9744aaf4b45aacd96aa7cfcb931ee3b558259",
    "umi.dtb": "e48ef15f2a6320c3b16a93e795e4231f8a693be2798dd1be0a5b9981ad1d046d",
    "shim.bin": "3d2f1118409c14c04e5467105670178ace3428f3a38640251fb216add63e7244",
}


def check_pin(name, data):
    if hashlib.sha256(data).hexdigest() != PINS[name]:
        raise ValueError(f"unreviewed input: {name}")


def copy_input(src, dest):
    data = src.read_bytes()
    if src.suffix in (".py", ".S"):
        data = data.replace(b"\r\n", b"\n")
    check_pin(src.name, data)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return data


def menu_payload(efi):
    """Independent byte-for-byte expectation for mkpayload.py, flags included."""
    def entry(name, data):
        return struct.pack("<16sII", name, len(data), 0) + data + bytes(-len(data) % 16)
    body = entry(b"loader.efi", efi) + entry(b"umi-ram-menu", b"1\0") + bytes(24)
    return struct.pack("<4sI", b"XNUP", len(body)) + body


def extract_shim(image, fd, dtb, ramdisk, payload):
    """Check all component boundaries and contents. No firmware is executed."""
    if len(image) < 1648 or image[:8] != b"ANDROID!":
        raise ValueError("missing Android boot header")
    ksize, _, rsize, _, second, _, _, page, version = struct.unpack_from("<9I", image, 8)
    recovery, offset, header = struct.unpack_from("<IQI", image, 1632)
    if (version, second, recovery, offset, header) != (1, 0, 0, 0, 1648):
        raise ValueError("expected Android v1 without extra stages")
    if page not in (2048, 4096, 8192, 16384) or image[48:64] != b"HACKiOS".ljust(16, b"\0"):
        raise ValueError("unexpected boot page or board label")
    end = page + ksize
    start = end + (-end % page)
    last = start + rsize
    if (not ksize or len(image) != last + (-last % page) or image[start:last] != ramdisk
            or any(image[end:start]) or any(image[last:])):
        raise ValueError("inconsistent image sizes, ramdisk or padding")
    gzip = zlib.decompressobj(31)
    raw = gzip.decompress(image[page:end], len(fd) + len(payload) + 4096)
    if not gzip.eof or gzip.unused_data != dtb:
        raise ValueError("invalid gzip stream or wrong appended DTB")
    tail = fd + payload
    tail += bytes(-len(tail) % 16)
    size = len(raw) - len(tail)
    if size <= 0 or size % 16 or raw[size:] != tail:
        raise ValueError("bad shim boundary, firmware or menu")
    return raw[:size]


def pack(tmp, umi, mu, core7=False, features=False, report=False, memory=False, exchange=False,
         heartbeat=False, mmu=False, handoff=False, m12=False, m13=False, m14=False, m15=False,
         m16=False, m17=False, m18=False):
    if m18 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff,
                    m12, m13, m14, m15, m16, m17)):
        raise ValueError("M18 requires a separate package")
    if m17 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16)):
        raise ValueError("M17 requires a separate package")
    if m16 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15)):
        raise ValueError("M16 requires a separate package")
    if m15 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13, m14)):
        raise ValueError("M15 requires a separate package")
    if m14 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13)):
        raise ValueError("M14 requires a separate package")
    if handoff and any((core7, features, report, memory, exchange, heartbeat, mmu)):
        raise ValueError("M11 requires a separate package")
    out = OUT.with_name("umi26-ram-m7") if memory else OUT.with_name("umi26-ram-u6") if report else (
        OUT.with_name("umi26-ram-06") if features else OUT.with_name("umi26-ram-05") if core7 else OUT)
    if exchange:
        out = OUT.with_name("umi26-ram-m8")
    if heartbeat:
        out = OUT.with_name("umi26-ram-m9")
    if mmu:
        out = OUT.with_name("umi26-ram-m10")
    if handoff:
        out = OUT.with_name("umi26-ram-m11")
    if m12 or m13:
        out = OUT.with_name("umi26-ram-m13" if m13 else "umi26-ram-m12")
    if m14:
        out = OUT.with_name("umi26-ram-m14")
    if m15:
        out = OUT.with_name("umi26-ram-m15")
    if m16:
        out = OUT.with_name("umi26-ram-m16")
    if m17:
        out = OUT.with_name("umi26-ram-m17")
    if m18:
        out = OUT.with_name("umi26-ram-m18")
    efi = (out / "loader.efi").read_bytes()
    verify_efi(efi, core7, features, report, memory, exchange, heartbeat, mmu, handoff,
               m12, m13, m14, m15, m16, m17, m18)
    (tmp / "loader.efi").write_bytes(efi)
    for path in ("xnuloader/mkpayload.py", f"{UMI_TOOLS}/mkimage.py", f"{UMI_TOOLS}/bootshim.S"):
        copy_input(umi / path, tmp / path)
    res = tmp / RES
    for path in ("Scripts/mkbootimg.py", "ramdisk", "DTBs/umi.dtb"):
        copy_input(mu / "Resources" / path, res / path)
    fd = (mu / "Build/umiPkg/RELEASE_CLANGPDB/FV/SILICIUM_UEFI.fd").read_bytes()
    if len(fd) != FD_SIZE:
        raise ValueError("expected 3 MiB UMI UEFI")
    print(f"Local UEFI sha256={hashlib.sha256(fd).hexdigest()}", flush=True)
    (tmp / "umi.fd").write_bytes(fd)
    dtb = res / "DTBs/umi.dtb"
    board = subprocess.check_output(["fdtget", "-tx", dtb, "/", "qcom,board-id"], text=True)
    if board.strip() != "2b 0":
        raise ValueError("unexpected UMI board ID")
    (tmp / "menu.flag").write_bytes(b"1\0")
    subprocess.run([sys.executable, "xnuloader/mkpayload.py", "--no-version",
                    "-o", "menu.payload", "loader.efi=loader.efi", "umi-ram-menu=menu.flag"],
                   cwd=tmp, check=True)
    payload = (tmp / "menu.payload").read_bytes()
    if payload != menu_payload(efi):
        raise ValueError("unexpected XNUP menu contents")
    env = dict(os.environ, UEFI_TARGET="umi", UEFI_FD=str(tmp / "umi.fd"), DTB=str(dtb),
               FD_BASE=hex(FD_BASE), FD_SIZE=hex(FD_SIZE), PAYLOAD_BASE=hex(PAYLOAD_BASE))
    subprocess.run([sys.executable, f"{UMI_TOOLS}/mkimage.py", "-p", "menu.payload",
                    "-o", "umi26-menu.img"], cwd=tmp, env=env, check=True)
    image = (tmp / "umi26-menu.img").read_bytes()
    shim = extract_shim(image, fd, dtb.read_bytes(), (res / "ramdisk").read_bytes(), payload)
    check_pin("shim.bin", shim)
    (out / "menu.payload").write_bytes(payload)
    (out / "umi26-menu.img").write_bytes(image)
    kind = ("M18 RAM XNU 600 rounds with two timed workers" if m18 else
            "M17 RAM XNU repeated timed worker wakeups" if m17 else
            "M16 RAM XNU timed worker wakeup" if m16 else
            "M15 RAM XNU timer IRQ heartbeats" if m15 else
            "M14 RAM XNU virtual timer IRQ check" if m14 else "M13 RAM XNU read-only GIC check" if m13 else
            "M12 RAM XNU to pre-GIC stop" if m12 else "RAM menu only")
    print(f"PASS: v1, UMI DTB, shim, UEFI, {kind}. Image sha256={hashlib.sha256(image).hexdigest()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--core7", action="store_true", help="package only the ZH-05 diagnostic")
    profile.add_argument("--features", action="store_true", help="package only the ZH-06 diagnostic")
    profile.add_argument("--usb-report", action="store_true", help="package the U6 USB report diagnostic")
    profile.add_argument("--memory-test", action="store_true", help="package the M7 reservation test")
    profile.add_argument("--exchange", action="store_true", help="package the M8 exchange test")
    profile.add_argument("--mmu-test", action="store_true", help="M10 CPU 7 with 16 KiB translation")
    profile.add_argument("--handoff", action="store_true", help="package the M11 high VA handoff test")
    profile.add_argument("--m18", action="store_true", help="package the local M18 XNU experiment")
    profile.add_argument("--m17", action="store_true", help="package the local M17 XNU experiment")
    profile.add_argument("--m16", action="store_true", help="package the local M16 XNU experiment")
    profile.add_argument("--m15", action="store_true", help="package the local M15 XNU experiment")
    profile.add_argument("--m14", action="store_true", help="package the local M14 XNU experiment")
    profile.add_argument("--m13", action="store_true", help="package the local M13 XNU experiment")
    profile.add_argument("--m12", action="store_true", help="package the local M12 XNU experiment")
    profile.add_argument("--heartbeat", action="store_true", help="package the M9 RAM execution test")
    parser.add_argument("--umi", required=True, type=Path, help="UMI checkout with original tools")
    parser.add_argument("--mu", required=True, type=Path, help="locally built UMI Mu-Silicium tree")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="umi26-menu-") as work:
            pack(Path(work).resolve(), args.umi, args.mu, args.core7, args.features, args.usb_report,
                 args.memory_test, args.exchange, args.heartbeat, args.mmu_test, args.handoff,
                 args.m12, args.m13, args.m14, args.m15, args.m16, args.m17, args.m18)
    except (ValueError, OSError, zlib.error, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
