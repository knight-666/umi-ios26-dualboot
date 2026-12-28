"""Build the pinned alioth PMIC buttons driver against a local UMI XNU header tree."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from . import umi_touch
    from .build_xnu_probe import ROOT, compile_board, compile_component
else:
    import umi_touch
    from build_xnu_probe import ROOT, compile_board, compile_component

# xiongnemo/hakios-alioth27 7a72a4809f6b7bd17fe20ea57b1332deb6298a97
PIN = {
    "tools/boards.py": "813be30a80ba179f4c003f2c978c164b17ca66e364f2340d9e57323e39edab5a",
    "tools/boardfile.py": "ac9a317c1d57c4f3f353c5c07b970c9dfc0aee084c6ed1b23dcb4230b98c5841",
    "tools/devicetree.py": "521dc6fc48f740cd08f5a00884dba1f57bf38b1e27ad17430d00ba952ca1c515",
    "drivers/board/board.h": "74b2357fc89c1e9009ed383a4d96c509e57349455ce75420bad07bac4dfded6c",
    "drivers/board/buttons.c": "318584224569bccd9ed706962a383cda0d1b6c7b427c28019f4e2d63d946ead8",
    "drivers/board/kernel.h": "e604c2cc4ee12516796d0f81bc9f173535e00d6f9b7ee1c3f3292345beb2e8cf",
    "drivers/board/mmio.h": "93ed6a19d57c81ac000dc30522c13a39150b345325eaa541029bcecf3dfb37a7",
    "drivers/board/spmi.h": "ca8cf3efb2b7d91226acbeec13907e445c309635483a896e3dcfb4d9025d3c70",
    "include/board/input.h": "58c65d445d42ba9b5cd1e7b8a78456882f5cdfbf552d674ef7d6abe71b95675e",
}


def stage(source, tmp):
    for name, digest in PIN.items():
        data = (source / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"unexpected alioth revision: {name}")
        dst = tmp / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    device = tmp / "devices/umi"
    device.mkdir(parents=True)
    for name, marker, extra in [
        ("board.dts", "features = <>;", """features = "buttons-pmic";
    buttons {
        pon = <0x008>;
        pon-name = "PM8150 PON";
        volume-up = <0x0c5>;
        volume-up-name = "PM8150 GPIO6";
    };"""),
        ("soc.dtsi", "platform {", """spmi {
        core = <0x0c440000>;
        cnfg = <0x0c40a000>;
        observer = <0x0e600000>;
        ee = <0>;
    };
    platform {"""),
    ]:
        original = (ROOT / "devices/umi" / name).read_text()
        if original.count(marker) != 1:
            raise ValueError(f"unexpected UMI layout in {name}")
        (device / name).write_text(original.replace(marker, extra))
    env = dict(os.environ, DARWIN_DEVICES="", HAKIOS_DEVICES="", PYTHONPATH="")
    gen = [sys.executable, "tools/boards.py", "--devices", str(tmp / "devices")]
    for args in (["check"], ["gen", "--out", str(tmp)]):
        subprocess.run(gen + args, env=env, cwd=tmp, check=True)


def test_model(source, tmp, inc):
    model = Path("workbench/spmi_model.h")
    fake = Path("workbench/fakekernel")
    inputs = [p.relative_to(source) for p in (source / fake).rglob("*") if p.is_file()]
    digest = hashlib.sha256()
    for path in sorted([model, *inputs]):
        data = (source / path).read_bytes().replace(b"\r\n", b"\n")
        digest.update(path.as_posix().encode() + b"\0" + hashlib.sha256(data).digest())
        (tmp / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp / path).write_bytes(data)
    if digest.hexdigest() != "57f9a1dc3d858b44c62d2a59f7f9fb7d80d3fb48b5567c12749468c8ba05fdaa":
        raise ValueError("unexpected alioth test model")
    (tmp / fake / "pexpert/protos.h").write_text('#include "fakekernel.h"\n')
    subprocess.run(["clang", "-std=gnu11", "-O2", "-pthread", "-DKERNEL=1",
                    "-DHAKIOS_MMIO_TEST=1", "-Wno-format", "-I", tmp / fake,
                    "-I", tmp / "workbench", "-I", inc, tmp / fake / "fakekernel.c",
                    ROOT / "kernel/umi26_board.c", ROOT / "kernel/umi26_buttons.c",
                    ROOT / "tests/umi_buttons.c", "-o", tmp / "model"], cwd=tmp, check=True)
    for name in ("gen1", "gen2", "bad-pin", "off", "other", "touch-only", "invalid"):
        subprocess.run([tmp / "model", name], check=True, timeout=10, stdout=subprocess.DEVNULL)
        print(f"UMI button model: {name} passed")


def hook_bsd(data, touch=False):
    if hashlib.sha256(data).hexdigest() != "2a326866ade7655e132f5e65145a6ac75067afc8525703394a43f49f62473be2":
        raise ValueError("expected XNU 12377.121.6 bsd_init.c")
    marker = b"\tbsd_utaskbootstrap();"
    if data.count(marker) != 1:
        raise ValueError("unexpected BSD startup layout")
    calls = b"""\t{
        extern void umi26_buttons_start(void);
        umi26_buttons_start();
    }
"""
    if touch:
        calls += b"""\t{
        extern void umi26_touch_start(void);
        umi26_touch_start();
    }
"""
    return data.replace(marker, calls + marker)


def build(source, tree, tmp, touch=None):
    stage(source, tmp)
    for name in ("umi26_board.c", "umi26_early.c"):
        compile_board(tmp, ROOT / "kernel" / name, tree, common=True)
    inc = tmp / "common-include"
    (inc / "sys/board").mkdir(parents=True)
    shutil.copyfile(tmp / "include/board/input.h", inc / "sys/board/input.h")
    for name in ("kernel.h", "spmi.h", "mmio.h"):
        shutil.copyfile(tmp / "drivers/board" / name, inc / name)
    # Drop the dependency on the alioth bootloader's separate log buffer.
    driver = (tmp / "drivers/board/buttons.c").read_text()
    for line in ('#include "log.h"', 'HAKIOS_DEFINE_SAY(true)', '#define printf say'):
        if driver.splitlines().count(line) != 1:
            raise ValueError("unexpected alioth logging interface")
        driver = driver.replace(line + "\n", "")
    (inc / "buttons.c").write_text(driver)
    compile_component(tmp, ROOT / "kernel/umi26_buttons.c", tree, inc, "umi26_board")
    startup = inc / "bsd_init.c"
    startup.write_bytes(hook_bsd((tree / "bsd/kern/bsd_init.c").read_bytes(), touch is not None))
    compile_component(tmp, startup, tree, inc, "bsd_init")
    test_model(source, tmp, inc)
    if touch is not None:
        umi_touch.build_touch(touch, tmp, tree, inc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("alioth", "tree", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--umi-touch", type=Path, help="pinned legacy Mi 10 source tree")
    args = parser.parse_args()
    args.out.mkdir()
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory).resolve()
        build(args.alioth.resolve(), args.tree.resolve(), tmp, args.umi_touch)
        names = ("umi26_early.o", "umi26_board.o", "umi26_buttons.o", "bsd_init.o")
        for name in names + (umi_touch.OBJECTS if args.umi_touch else ()):
            shutil.copyfile(tmp / name, args.out / name)
