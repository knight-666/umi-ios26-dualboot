"""Build the experimental UMI RAM-menu loader in a disposable source tree.

The checks only need public source. The optional EFI build uses headers from
a locally prepared UMI build. It never talks to a phone or modifies that build.
"""
import argparse
import hashlib
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Exact inputs, using LF endings. See docs/loader.md for upstream revisions.
PINS = {
    "loader.c": "e15dd3702ec64a466d91eb7c37f2a7a1548ddfb0ab85cce34d0760f168736bd0",
    "rammenu.c": "32a9e090d0c26f0df4f157a96999366496c13d51b1c6ca6fcc4a4a341bab8a99",
    "efi.h": "20e76797aa1f416ccaba70572e5aa27f1ef5992d7e0581f5fb13a82afac0a935",
    "umi_rng.h": "f193db8bf11d80141b9e5a7719ad5ac936c7b0daf51eaebe73d4f864956391d3",
    "darwinfile.c": "74d4dc98fde15ae828f26693a60447ddcb942659fea9e3d1142cd54af787cb6b",
    "flashboot.c": "bbe418c2a88c39a9e3feb53be0c8677492b911e0178ad5ba50211f837123dcf5",
    "crypto.c": "9cecc9df8dca7c961a3383c43d2ea14b06f7975d3dd91048ec81b359b57deb69",
    "xnu.h": "2a48e15ee04464e52ca479662925033a668e0192db6ea876886db149b05226ec",
}


def pinned(path):
    data = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != PINS[path.name]:
        raise ValueError(f"unexpected source revision: {path.name}")
    return data


def stage(umi, darwin, tmp, xnu_probe=False):
    for name in PINS:
        src = (darwin / "arch/arm64/boot/src" if name == "xnu.h"
               else umi / "devices/xiaomi-mi-10/loader")
        (tmp / name).write_bytes(pinned(src / name))
    subprocess.run(["patch", "--batch", "--fuzz=0", "--forward", "-p1"],
                   cwd=tmp, input=(ROOT / "loader/umi26.patch").read_bytes(), check=True)
    for name in ("umi26.h", "umi26_draw.h", "umi26_labels.h", "umi26_labels5.h",
                 "umi26_observe.h", "umi26_core7.h", "umi26_labels6.h", "umi26_report.h",
                 "umi26_memory.h", "umi26_exchange.h", "umi26_cache.h", "umi26_heartbeat.h",
                 "umi26_m9_code.h", "umi26_m10_code.h", "umi26_m10_tables.h",
                 "umi26_m11_code.h", "umi26_m11_tables.h", "umi26_m11_handoff.h",
                 "umi26_m12.h", "umi26_m12_check.h", "umi26_m13_check.h", "umi26_m14_check.h",
                 "umi26_m15_check.h", "umi26_m16_check.h", "umi26_m17_check.h",
                 "umi26_m18_check.h"):
        (tmp / name).write_bytes((ROOT / "loader" / name).read_bytes())
    (tmp / "umi26_layout.h").write_bytes((ROOT / "kernel/umi26_layout.h").read_bytes())
    (tmp / "umi26_seed.h").write_bytes((ROOT / "loader/umi26_seed.h").read_bytes())
    if xnu_probe:
        source = (tmp / "loader.c").read_text()
        for old, new in (
                ('#include "umi_rng.h"', '#include "umi26_seed.h"'),
                ("uint8_t seed[64];", "uint8_t seed[UMI26_SEED_BYTES];"),
                ("umi_rng_seed(BS, seed)", "umi26_seed(BS, seed)"),
                ("EFI RNG supplied 64 bytes", "EFI RNG supplied 256 bytes")):
            if source.count(old) != 1:
                raise ValueError("unexpected UMI entropy provider")
            source = source.replace(old, new)
        (tmp / "loader.c").write_text(source)


def between(text, left, right):
    i = text.index(left)
    return text[i:text.index(right, i)]


def isolate(tmp):
    """Compile the actual patched parser, DT writer and key handling with mock I/O."""
    u = (tmp / "loader.c").read_text(encoding="utf-8")
    d = (tmp / "xnu.h").read_text(encoding="utf-8")
    m = (tmp / "rammenu.c").read_text(encoding="utf-8")
    chunks = {
        "watch_types": between(u, "struct kernel_live {", "};") + "};\n"
                       + between(u, "#define KERNEL_LIVE_MAGIC2", "#define NOTE_SECONDS"),
        "watch_poll": between(u, "if (arrived && live != NULL) {", "if (block_enabled) {"),
        "abi": between(u, "struct boot_video {", "#define MH_MAGIC_64"),
        "target": between(d, "struct boot_video {", "#define MH_MAGIC_64"),
        "payload": between(u, "struct payload_header {", "#define KERNEL_VIRT_BASE")
                   + between(u, "struct payload_info {", "/* NVRAM image"),
        "strings": between(u, "static size_t\nstr_len(", "/*\n * Set once"),
        "dt": between(u, "struct dt_writer {", "static void\ndt_prop_u32(")
              + between(u, "static void\ndt_begin(", "/* Platform description"),
        "publish": between(u, 'dt_prop_str(&w, "hakios-board"', 'dt_prop_u32(&w, "display-scale"'),
        "accept": between(u, "if (!parse_payload(&pi, 1) || pi.kernel == NULL)",
                          "reboot_after_kernel_return = payload_reboots"),
        "initial": between(u, "if (!parse_payload(&pi, 0) || !pi.ram_menu",
                           "BS->set_watchdog_timer(0, 0, 0, NULL);"),
        "keys": between(m, "#define UMI_MENU_TIMEOUT_SECONDS", "static uint32_t\numi_menu_read32"),
        "picker": m[m.index("static void\numi_menu_open("):],
    }
    for name, source in chunks.items():
        (tmp / (name + ".inc")).write_text(source, encoding="utf-8")


def report_source(source, memory=False, exchange=False, heartbeat=False, mmu=False, handoff=False,
                  m12=False, m13=False, m14=False, m15=False, m16=False, m17=False, m18=False):
    """Adapt only the pinned local loader. Exclude its full fastboot command loop."""
    if sum((memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16, m17, m18)) > 1:
        raise ValueError("select one USB report")
    serial = "static const uint8_t usb_str_serial[18] = "
    if source.count(serial) != 1:
        raise ValueError("unexpected USB serial descriptor")
    line = next(s for s in source.splitlines() if s.startswith(serial))
    identity = ("UMI26M18" if m18 else "UMI26M17" if m17 else "UMI26M16" if m16 else "UMI26M15" if m15 else
                "UMI26M14" if m14 else "UMI26M13" if m13 else "UMI26M12" if m12 else
                "UMI26M11" if handoff else "UMI26M10" if mmu else "UMI26M09" if heartbeat else
                "UMI26M08" if exchange else "UMI26M07" if memory else "UMI26U06")
    descriptor = "{18, 3, " + ", ".join(str(ord(c)) + ", 0" for c in identity) + "};"
    trial = "umi26_memory_result = umi26_memory_test(BS);\n\t\t" if memory else ""
    if exchange:
        trial = "umi26_exchange_once(BS);\n\t\t"
    if heartbeat or mmu or handoff:
        trial = "umi26_heartbeat_once(BS);\n\t\t"
    if m12 or m13 or m14 or m15 or m16 or m17 or m18:
        trial = "umi26_m12_once(BS);\n\t\t"
    changes = (
        (line, serial + descriptor),
        ("static int download_to_ramdisk;", ""),
        ("usb_wait_for_link();", "usb_connected = 0;"),
        ('#include "rammenu.c"', '#include "rammenu.c"\n#include "umi26_report.h"'),
        ("if (!pi.usb_mode) {", "if (pi.usb_mode) return 0x8000000000000003ULL;\n\t{"),
        ("umi26_preview_start();", trial + "umi26_preview_start();\n\t\tint report = usb_start();"),
        ("while (umi26_preview_waiting()) {",
         "while (umi26_preview_waiting()) {\n\t\t\tif (report) umi26_report_tick();"),
    )
    for old, new in changes:
        if source.count(old) != 1:
            raise ValueError("unexpected USB report integration point")
        source = source.replace(old, new)
    marker = "\n\tumi_ram_menu_mode = 1;\n\tif (usb_start()) {"
    if source.count(marker) != 1 or not source.endswith("\treturn 0;\n}\n"):
        raise ValueError("unexpected end of UMI entry point")
    body, removed = source.split(marker)
    if removed.count("usb_command_loop();") != 1 or "umi26_report_tick();" not in body:
        raise ValueError("could not isolate the USB report loop")
    # Remove the general command dispatcher even from unused code paths.
    dispatch = between(body, "fb_command(char *cmd)\n{", "static void\nusb_poll_command(void)")
    if dispatch.count('"download:"') < 1 or dispatch.count('"oem run"') < 1:
        raise ValueError("unexpected general USB dispatcher")
    body = body.replace(dispatch, "fb_command(char *cmd)\n{\n\t(void)cmd;\n}\n\n")
    return body + "\n}\n"


def verify_efi(data, core7=False, features=False, report=False, memory=False, exchange=False,
               heartbeat=False, mmu=False, handoff=False, m12=False, m13=False, m14=False, m15=False,
               m16=False, m17=False, m18=False):
    if m18 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff,
                    m12, m13, m14, m15, m16, m17)):
        raise ValueError("M18 requires a separate build")
    if m17 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16)):
        raise ValueError("M17 requires a separate build")
    if m16 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15)):
        raise ValueError("M16 requires a separate build")
    if m15 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13, m14)):
        raise ValueError("M15 requires a separate build")
    if m14 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12, m13)):
        raise ValueError("M14 requires a separate build")
    if m13 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff, m12)):
        raise ValueError("M13 requires a separate build")
    if m12 and any((core7, features, report, memory, exchange, heartbeat, mmu, handoff)):
        raise ValueError("M12 requires a separate build")
    if handoff and any((core7, features, report, memory, exchange, heartbeat, mmu)):
        raise ValueError("M11 requires a separate build")
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("missing DOS header")
    pe = struct.unpack_from("<I", data, 60)[0]
    if pe + 94 > len(data) or data[pe:pe+4] != b"PE\0\0":
        raise ValueError("missing PE header")
    machine = struct.unpack_from("<H", data, pe+4)[0]
    magic = struct.unpack_from("<H", data, pe+24)[0]
    subsystem = struct.unpack_from("<H", data, pe+24+68)[0]
    if (machine, magic, subsystem) != (0xAA64, 0x20B, 10):
        raise ValueError("expected PE32+ ARM64 EFI application")
    for word in (b"darwin-board\0", b"hakios-board\0", b"umi26-abi\0", b"UMI26: RAM menu",
                 b"UMI26 1024 RAM MENU ZH-M18" if m18 else
                 b"UMI26 1024 RAM MENU ZH-M17" if m17 else
                 b"UMI26 1024 RAM MENU ZH-M16" if m16 else
                 b"UMI26 1024 RAM MENU ZH-M15" if m15 else
                 b"UMI26 1024 RAM MENU ZH-M14" if m14 else
                 b"UMI26 1024 RAM MENU ZH-M13" if m13 else
                 b"UMI26 1024 RAM MENU ZH-M12" if m12 else
                 b"UMI26 1024 RAM MENU ZH-M11" if handoff else
                 b"UMI26 1024 RAM MENU ZH-M10" if mmu else
                 b"UMI26 1024 RAM MENU ZH-M9" if heartbeat else
                 b"UMI26 1024 RAM MENU ZH-M8" if exchange else
                 b"UMI26 1024 RAM MENU ZH-M7" if memory else
                 b"UMI26 1024 RAM MENU ZH-U6" if report else
                 b"UMI26 1024 RAM MENU ZH-06" if features else
                 b"UMI26 1024 RAM MENU ZH-05" if core7 else b"UMI26 1024 RAM MENU ZH-04"):
        if word not in data:
            raise ValueError(f"missing expected loader string: {word!r}")
    if report and ("UMI26U06".encode("utf-16le") not in data or b"OKAYU6-" not in data):
        raise ValueError("missing diagnostic USB identity or report")
    if memory and ("UMI26M07".encode("utf-16le") not in data or b"OKAYM7-" not in data or
                   b"OKAYU6-" in data or "UMI26U06".encode("utf-16le") in data):
        raise ValueError("missing or ambiguous M7 diagnostic")
    if exchange and ("UMI26M08".encode("utf-16le") not in data or b"OKAYM8-" not in data or
                     b"OKAYU6-" in data or b"OKAYM7-" in data):
        raise ValueError("missing or ambiguous M8 diagnostic")
    if heartbeat and ("UMI26M09".encode("utf-16le") not in data or b"OKAYM9-" not in data or
                      any(tag in data for tag in (b"OKAYU6-", b"OKAYM7-", b"OKAYM8-"))):
        raise ValueError("missing or ambiguous M9 diagnostic")
    if mmu and ("UMI26M10".encode("utf-16le") not in data or b"OKAYM10-" not in data or
                any(tag in data for tag in (b"OKAYU6-", b"OKAYM7-", b"OKAYM8-", b"OKAYM9-",
                                            "UMI26M09".encode("utf-16le")))):
        raise ValueError("missing or ambiguous M10 diagnostic")
    if not mmu and b"OKAYM10-" in data:
        raise ValueError("unexpected M10 diagnostic")
    m11 = ("UMI26M11".encode("utf-16le"), b"OKAYM11-", b"UMI26 1024 RAM MENU ZH-M11")
    if handoff:
        if not all(tag in data for tag in m11):
            raise ValueError("missing M11 diagnostic")
        for profile in ("U6", "M7", "M8", "M9", "M10"):
            serial = f"UMI26{profile[0]}{int(profile[1:]):02d}".encode("utf-16le")
            if (serial in data or f"OKAY{profile}-".encode() in data or
                    f"UMI26 1024 RAM MENU ZH-{profile}".encode() in data):
                raise ValueError("ambiguous M11 diagnostic")
    elif any(tag in data for tag in m11):
        raise ValueError("unexpected M11 diagnostic")
    tags = ("UMI26M12".encode("utf-16le"), b"OKAYM12-", b"UMI26 1024 RAM MENU ZH-M12")
    if m12:
        if not all(tag in data for tag in tags) or len(data) < 0x1000000 or any(
                b"OKAY" + tag + b"-" in data for tag in (b"U6", b"M7", b"M8", b"M9", b"M10", b"M11")):
            raise ValueError("missing or ambiguous M12 diagnostic")
    elif any(tag in data for tag in tags):
        raise ValueError("unexpected M12 diagnostic")
    tags = ("UMI26M13".encode("utf-16le"), b"OKAYM13-", b"UMI26 1024 RAM MENU ZH-M13")
    if m13:
        if not all(tag in data for tag in tags) or len(data) < 0x1000000 or any(
                b"OKAY" + tag + b"-" in data for tag in (b"U6", b"M7", b"M8", b"M9", b"M10", b"M11", b"M12")):
            raise ValueError("missing or ambiguous M13 diagnostic")
    elif any(tag in data for tag in tags):
        raise ValueError("unexpected M13 diagnostic")
    for number, enabled in ((14, m14), (15, m15), (16, m16), (17, m17), (18, m18)):
        tags = (f"UMI26M{number}".encode("utf-16le"), f"OKAYM{number}-".encode(),
                f"UMI26 1024 RAM MENU ZH-M{number}".encode())
        if not enabled:
            if any(tag in data for tag in tags):
                raise ValueError(f"unexpected M{number} diagnostic")
            continue
        if not all(tag in data for tag in tags) or len(data) < 0x1000000:
            raise ValueError(f"missing M{number} diagnostic")
        if any(b"UMI26 1024 RAM MENU ZH-" + v in data for v in (b"04", b"05", b"06")):
            raise ValueError(f"ambiguous M{number} menu")
        for profile in ("U6", "M7", "M8", "M9", "M10"):
            serial = f"UMI26{profile[0]}{int(profile[1:]):02d}".encode("utf-16le")
            if (serial in data or f"OKAY{profile}-".encode() in data or
                    f"UMI26 1024 RAM MENU ZH-{profile}".encode() in data):
                raise ValueError(f"ambiguous M{number} diagnostic")
    diagnostic = any((report, memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16, m17, m18))
    if diagnostic and any(word in data for word in (b"download:", b"oem run", b"oem survey")):
        raise ValueError("unexpected command dispatcher in read-only diagnostic")


def check_xnu(tmp, header):
    data = header.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != "479a74f100116358a0e425d8deefc62c5bcbee72e49e69721c9e2d9c53465cd3":
        raise ValueError("expected Apple xnu-12377.121.6 pexpert/pexpert/arm64/boot.h")
    # Only the self-contained declarations. The original header needs a full kernel tree.
    decls = between(data.decode("utf-8"), "#define BOOT_LINE_LENGTH", "#define SOC_DEVICE_TYPE")
    (tmp / "apple.inc").write_text(decls, encoding="utf-8")
    subprocess.run(["clang", "--target=arm64-apple-darwin", "-ffreestanding", "-std=c11",
                    "-Wall", "-Wextra", "-Werror", "-fsyntax-only", "-I", str(tmp),
                    str(ROOT / "tests/umi26_xnu.c")], cwd=tmp, check=True)
    print("PASS: Apple XNU 12377.121.6 ARM64 boot_args and Boot_Video")


def check(tmp, menu=None, xnu_boot=None):
    isolate(tmp)
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    str(ROOT / "tests/umi26_report.c"), "-o", "report-test"], cwd=tmp, check=True)
    subprocess.run([str(tmp / "report-test")], cwd=tmp, check=True, capture_output=True, timeout=5)
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-I", str(tmp), str(ROOT / "tests/umi26_seed.c"), "-o", "seed-test"],
                   cwd=tmp, check=True)
    subprocess.run([str(tmp / "seed-test")], cwd=tmp, check=True)
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-I", str(tmp), str(ROOT / "tests/umi26_pulse.c"), "-o", "pulse-test"],
                   cwd=tmp, check=True)
    subprocess.run([str(tmp / "pulse-test")], cwd=tmp, check=True)
    if xnu_boot:
        check_xnu(tmp, xnu_boot)
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-I", str(tmp), str(ROOT / "tests/umi26_host.c"), "-o", "host-test"],
                   cwd=tmp, check=True)
    command = [str(tmp / "host-test")]
    if menu is not None:
        command.append(str(menu.resolve()))
    subprocess.run(command, cwd=tmp, check=True)
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-DUMI26_CORE7", "-I", str(tmp), str(ROOT / "tests/umi26_host.c"),
                    "-o", "core-test"], cwd=tmp, check=True)
    subprocess.run([str(tmp / "core-test"), *command[1:]], cwd=tmp, check=True, timeout=15)
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-DUMI26_CORE7", "-DUMI26_FEATURES", "-I", str(tmp),
                    str(ROOT / "tests/umi26_host.c"), "-o", "feature-test"], cwd=tmp, check=True)
    subprocess.run([str(tmp / "feature-test"), *command[1:]], cwd=tmp, check=True, timeout=15)


def build(tmp, headers, core7=False, xnu_probe=False, features=False, report=False,
          memory=False, exchange=False, heartbeat=False, mmu=False, handoff=False,
          m12=False, m13=False, m14=False, m15=False, m16=False, m17=False, m18=False):
    profiles = (m12, m13, m14, m15, m16, m17, m18)
    trials = sum((memory, exchange, heartbeat, mmu, handoff, *profiles))
    if trials and (core7 or xnu_probe or features or report or trials > 1):
        raise ValueError("M7 through M18 require separate builds")
    if any(profiles):
        config = (tmp / "m12-config.h").read_text().splitlines()
        profile = 12 + profiles.index(True)
        if ([s for s in config if s.startswith("#define M12_PROFILE ")] != [f"#define M12_PROFILE {profile}"] or
                [s for s in config if s.startswith("#define M12_VIRTUAL ")] != ["#define M12_VIRTUAL 0"] or
                sum(s.startswith("#define M12_ROUNDS ") for s in config) != int(m17 or m18)):
            raise ValueError("incompatible staged XNU profile for UMI")
    if report or trials:
        features = report
        loader = tmp / "loader.c"
        loader.write_text(report_source(loader.read_text(), memory, exchange, heartbeat, mmu,
                                        handoff, *profiles))
    for name in ("identity.h", "owner_key.h", "darwin_identity.h"):
        if not (headers / name).is_file():
            raise ValueError(f"missing local UMI prerequisite: {name}")
    subprocess.run(["clang", "--target=aarch64-unknown-windows", "-ffreestanding",
                    "-fno-builtin", "-fno-stack-protector", "-fshort-wchar", "-mgeneral-regs-only",
                    "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                    "-Wno-unused-function", "-DLOADER_UMI", *(["-DUMI26_CORE7"] if core7 or features else []),
                    *(["-DUMI26_FEATURES"] if features else []),
                    *(["-DUMI26_USB_REPORT"] if report or trials else []),
                    *(["-DUMI26_MEMORY_TEST"] if trials else []),
                    *(["-DUMI26_HEARTBEAT"] if heartbeat or mmu or handoff else []),
                    *(["-DUMI26_MMU_TEST"] if mmu or handoff else []),
                    *(["-DUMI26_M12"] if any(profiles) else []),
                    *(["-DUMI26_M13"] if m13 else []),
                    *(["-DUMI26_M14"] if m14 else []),
                    *(["-DUMI26_M15"] if m15 else []),
                    *(["-DUMI26_M16"] if m16 else []),
                    *(["-DUMI26_M17"] if m17 else []),
                    *(["-DUMI26_M18"] if m18 else []),
                    *(["-DUMI26_HANDOFF"] if handoff else []),
                    *(["-DUMI26_EXCHANGE"] if exchange else []),
                    "-I", str(headers.resolve()),
                    "-c", "loader.c", "-o", "umi26.obj"], cwd=tmp, check=True)
    subprocess.run(["lld-link", "/subsystem:efi_application", "/entry:efi_main",
                    "/nodefaultlib", "/base:0xA1000000", "/timestamp:0",
                    "/out:umi26.efi", "umi26.obj"], cwd=tmp, check=True)
    data = (tmp / "umi26.efi").read_bytes()
    verify_efi(data, core7, features, report, memory, exchange, heartbeat, mmu, handoff, *profiles)
    if any(profiles) and data.count((tmp / "m12.bin").read_bytes()) != 1:
        raise ValueError("EFI must embed exactly one matching XNU image")
    if xnu_probe and b"EFI RNG supplied 256 bytes" not in data:
        raise ValueError("missing XNU entropy adapter")
    out = ROOT / "out" / ("umi26-xnu-probe" if xnu_probe else
                          "umi26-ram-m18" if m18 else
                          "umi26-ram-m17" if m17 else
                          "umi26-ram-m16" if m16 else
                          "umi26-ram-m15" if m15 else
                          "umi26-ram-m14" if m14 else
                          "umi26-ram-m13" if m13 else
                          "umi26-ram-m12" if m12 else
                          "umi26-ram-m11" if handoff else "umi26-ram-m10" if mmu else
                          "umi26-ram-m9" if heartbeat else "umi26-ram-m8" if exchange else
                          "umi26-ram-m7" if memory else
                          "umi26-ram-u6" if report else
                          "umi26-ram-06" if features else
                          "umi26-ram-05" if core7 else "umi26-ram-04")
    out.mkdir(parents=True, exist_ok=True)
    dest = out / "loader.efi"
    dest.write_bytes(data)
    print(f"ARM64 EFI application, {len(data)} bytes, sha256={hashlib.sha256(data).hexdigest()}")
    print(f"Local build only: {dest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--umi", required=True, type=Path)
    parser.add_argument("--darwin", required=True, type=Path)
    parser.add_argument("--headers", type=Path, help="also link EFI using pre-existing UMI headers")
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--core7", action="store_true", help="ZH-05 one-shot PSCI core test")
    profile.add_argument("--features", action="store_true", help="ZH-06 core 0/7 feature report")
    profile.add_argument("--usb-report", action="store_true", help="U6 read-only USB feature report")
    profile.add_argument("--memory-test", action="store_true", help="M7 UEFI RAM claim and release only")
    profile.add_argument("--exchange", action="store_true", help="M8 three supervised RAM exchanges")
    profile.add_argument("--mmu-test", action="store_true", help="M10 CPU 7 with 16 KiB translation")
    profile.add_argument("--handoff", action="store_true", help="M11 high VA, boot arguments and cached beats")
    profile.add_argument("--m18", type=Path, help="local --m18 standalone XNU, 600 rounds with two timed workers")
    profile.add_argument("--m17", type=Path, help="local --m17 standalone XNU, 600 timed worker wakeups")
    profile.add_argument("--m16", type=Path, help="local --m16 standalone XNU, timed worker wakeup")
    profile.add_argument("--m15", type=Path, help="local --m15 standalone XNU, timer IRQ heartbeats")
    profile.add_argument("--m14", type=Path, help="local --m14 standalone XNU, single virtual timer IRQ")
    profile.add_argument("--m13", type=Path, help="local --m13 standalone XNU, read-only GIC survey")
    profile.add_argument("--m12", type=Path, help="local --m12 standalone XNU, stops before GIC")
    parser.add_argument("--nm", default="llvm-nm")
    profile.add_argument("--heartbeat", action="store_true", help="M9 fixed RAM program and five beats")
    parser.add_argument("--xnu-probe", action="store_true", help="separate offline 256-byte RNG build")
    parser.add_argument("--check-menu", type=Path, help="test a locally packed menu.payload in C")
    parser.add_argument("--xnu-boot", type=Path, help="also compare against Apple's ARM64 boot.h")
    args = parser.parse_args()
    if args.xnu_probe and any((args.features, args.usb_report, args.memory_test, args.exchange,
                               args.heartbeat, args.mmu_test, args.handoff, args.m12, args.m13,
                               args.m14, args.m15, args.m16, args.m17, args.m18)):
        parser.error("use --core7 for the separate offline XNU probe")
    try:
        with tempfile.TemporaryDirectory(prefix="umi26-") as work:
            tmp = Path(work)
            stage(args.umi, args.darwin, tmp, args.xnu_probe)
            check(tmp, args.check_menu, args.xnu_boot)
            kernel = args.m12 or args.m13 or args.m14 or args.m15 or args.m16 or args.m17 or args.m18
            if kernel:
                if not args.headers:
                    parser.error("--m12 through --m18 require --headers for EFI compilation")
                if __package__:
                    from . import m12_image
                else:
                    import m12_image
                m12_image.stage(tmp, kernel, args.nm, m13=bool(args.m13), m14=bool(args.m14),
                                m15=bool(args.m15), m16=bool(args.m16), m17=bool(args.m17), m18=bool(args.m18))
            if args.headers:
                build(tmp, args.headers, args.core7, args.xnu_probe, args.features, args.usb_report,
                      args.memory_test, args.exchange, args.heartbeat, args.mmu_test, args.handoff,
                      bool(args.m12), bool(args.m13), bool(args.m14), bool(args.m15), bool(args.m16),
                      bool(args.m17), bool(args.m18))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
