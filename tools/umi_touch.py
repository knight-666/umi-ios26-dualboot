"""Stage the Mi 10 ST FTS driver for an offline ARM64 kernel link."""
import hashlib
import subprocess

if __package__:
    from .build_xnu_probe import ROOT, compile_component
else:
    from build_xnu_probe import ROOT, compile_component

# JopangJovan/hackios-xnu-kernel-umi 30cc789da2fab3bce00bdcc8b9d016ae9df4f9d7
PINS = {
    "umi_touch.c": "f223e7461ed0d612973acc90d03679fb998e973fc6be6d49de28cfc58d95e8e9",
    "umi_rpmh.c": "929d744e119813dcdb9ee3c98203417f1b480671352759f2255397f189e66ce5",
    "umi_touch_boost.c": "51b57a436466e2eebb7383d3f0d5dd28f61d3a3e5d5a1487406859a918015959",
}
OBJECTS = ("umi26_touch.o", "umi_rpmh.o", "umi_touch_boost.o")


def section(text, start, end):
    left = text.index(start)
    return text[left:text.index(end, left + len(start))]


def adapt(source):
    path = source / "devices/xiaomi-mi-10/overlays/xnu/files/bsd/dev"
    drivers = {}
    for name, pin in PINS.items():
        data = (path / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f"unexpected UMI source: {name}")
        text = data.decode()
        text = text.replace("<sys/hakios.input.h>", "<sys/board/input.h>")
        # Keep normal kernel logging and omit raw contact packet dumps.
        text = text.replace(section(text, "/* Preserve hardware diagnostics",
                                    "extern vm_offset_t ml_io_map"), "")
        drivers[name] = text
    touch = drivers["umi_touch.c"]
    touch = touch.replace(section(touch, "\tstatic unsigned logged;", "\tunsigned type ="), "")
    if touch.count('"hakios-board"') != 1:
        raise ValueError("unexpected UMI board property")
    # Reset discards outstanding releases. End all contacts first, even if
    # the controller never comes back and no new packets arrive.
    drain = "\tumi_fts_drain();"
    if touch.count(drain) != 1:
        raise ValueError("unexpected FTS reset sequence")
    touch = touch.replace(drain, "\ttouch_report(0, st.x, st.y);\n" + drain)
    drivers["umi_touch.c"] = touch.replace('"hakios-board"', '"darwin-board"')
    # Only the touch rail. Do not include camera, modem, clock or WLAN clients.
    rpm = drivers["umi_rpmh.c"]
    rpm = (rpm[:rpm.index("int umi_rpmh_wifi_power")] +
           section(rpm, "/* Live downstream", "/*\n * One arbiter") +
           section(rpm, "static bool rh_poisoned;", "/* Single-command corner") +
           section(rpm, "static int\nrh_send_state(", "/* Camera owns") +
           section(rpm, "int\numi_rpmh_vreg_enable(", "/* Exact UMI supplies"))
    drivers["umi_rpmh.c"] = rpm.replace("extern lck_mtx_t hakios_rsc_lock;", """
static LCK_GRP_DECLARE(umi_rsc_group, "umi26-rpmh");
static LCK_MTX_DECLARE(hakios_rsc_lock, &umi_rsc_group);""")
    return drivers


def build_touch(source, tmp, tree, inc):
    drivers = adapt(source)
    for name, text in drivers.items():
        path = inc / name
        if name == "umi_touch.c":
            path.write_text(text)
        else:
            path.write_text('#undef PEXPERT_KERNEL_PRIVATE\n#include "board.h"\n' + text)
            compile_component(tmp, path, tree, inc, "umi26_board")
    compile_component(tmp, ROOT / "kernel/umi26_touch.c", tree, inc, "umi26_board")

    # Same decoder, startup gate and queue, with no MMIO code in the host test.
    text = drivers["umi_touch.c"]
    model = tmp / "touch-model"
    model.mkdir()
    (model / "umi_touch.c").write_text(
        section(text, "#define TOUCH_GPIO_CFG", "static int touch_sleep_chan;") +
        section(text, "static void\ntouch_report(", "#define UMI_FTS_ADDR") +
        section(text, "#define UMI_FTS_ADDR", "static void\numi_i2c_delay(") +
        section(text, "static int\numi_fts_fifo(", "static void\numi_touch_run(") +
        text[text.index("void umi_touch_init(void)\n{"):])
    fake = tmp / "workbench/fakekernel"
    subprocess.run(["clang", "-std=gnu11", "-O2", "-pthread", "-DKERNEL=1",
                    "-I", fake, "-I", model, "-I", inc, "-I", ROOT / "kernel",
                    fake / "fakekernel.c", ROOT / "kernel/umi26_board.c",
                    ROOT / "tests/umi_touch.c", "-o", model / "touch"], check=True, cwd=tmp)
    subprocess.run([model / "touch"], check=True, timeout=10)
