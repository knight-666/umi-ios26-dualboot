"""Run a local paired XNU from the real EFI allocation and polling path."""
import argparse
from collections import Counter
import os
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .build_loader import ROOT, pinned
    from .m12_image import stage
else:
    from build_loader import ROOT, pinned
    from m12_image import stage


TRACE_POINTS = ("_umi26_m17_after_spllo", "_umi26_m17_worker", "_umi26_m17_off",
                "_Switch_context", "_thread_call_enter1_delayed", "_thread_call_cancel_wait",
                "_rtclock_intr", "_trust_cache_runtime_init", "_bsd_init", "_panic")


def root_events(mode, sibling=False, tree=False, init_probe=False):
    """Expected (scheduler worker ordinal, XNU symbol) for a disposable root."""
    n = volume_requests(mode, True, tree, init_probe)
    init = ["_bdevsw_add"] * 2 + [
        "_umi26_volume_root_init", "_throttle_init", "_kauth_init", "_proc_ro_alloc", "_fdt_init",
        "_bsd_bufferinit", "_bufinit", "_vfsinit", "_vntblinit", "_vfs_event_init", "_nchinit",
        "_vfs_opv_init", "_devfs_sinit",
    ] + ["_devfs_make_node"] * 7 + [
        "_vnode_authorize_init", "_dev_findname", "_devfs_make_node", "_dev_findname",
    ]
    sector = ["_umi26_volume_read_sector", "_dev_findname", "_umi26_block_strategy",
              "_buf_biodone", "_umi26_block_done"]
    by_mount = ["_vfs_getvfs_by_mntonname", "_vfs_getvfs_with_vfsops"]
    first = ["_umi26_volume_run", "_vfs_fsadd", "_vfs_mountroot", "_bdevvp",
             "_VNOP_OPEN", "_VFS_MOUNT"] + sector * min(175 if tree else 19, n)
    second = ["_umi26_volume_check", "_dev_findname", "_dev_findname"]
    if mode == 2:
        first += ["_vfs_setfsprivate", "_vfs_getnewfsid", "_vfs_init_io_attributes",
                  "_VFS_START"] + by_mount + ["_vfs_fsremove"]
        # A lookup creates nodes on first use, then acquires references.
        create = ["_vnode_create", "_vnode_ref"]
        acquire = ["_vnode_getwithref"]

        def lookup(root, *components):
            first.extend(by_mount + ["_VFS_ROOT"] + (create if root else acquire))
            first.extend(["_namei", "_mac_vnode_check_lookup_preflight"])
            for node in components:
                first.extend(["_VNOP_LOOKUP"] + node)
            if tree:
                # namei drops its temporary directory use reference, even
                # on ENOENT. File retirement below releases a distinct one.
                first.append("_vnode_rele")
            first.append("_nameidone")

        if init_probe:
            lookup(True, create, [])
            lookup(False, acquire, create)
            first.append("_umi26_volume_init_read")
            for page in range(4):
                first.extend(["_vn_rdwr", "_mac_vnode_check_read", "_VNOP_READ"])
                if not page:
                    first.extend(sector * 13)
                first.append("_uiomove")
                if not page:
                    first.append("_grade_binary")
            for slots in (13, 5, 13):
                first.append("_umi26_volume_init_pages")
                first.extend(["_SHA256_Init", "_SHA256_Update", "_SHA256_Final"] * slots)
        elif tree:
            first.append("_umi26_volume_tree_paths")
            lookup(True, [])  # missing top-level directory
            lookup(False, create, create, [])  # valid basename under the wrong parent
            events = [(0, name) for name in init]
            for batch in range(500):
                if batch:
                    first = ["_umi26_volume_run", "_umi26_volume_tree_paths"]
                for group in range(4):
                    # The wrong-parent probe has already visited /D00/DATA.
                    new_dir = not batch % 100 and (batch or group)
                    directory = create if new_dir else acquire
                    lookup(False, directory, directory, create)
                    first.extend(["_VNOP_READ"] + sector * 2 + [
                        "_uiomove", "_VNOP_READ", "_uiomove", "_VNOP_READ",
                        "_vnode_recycle", "_vnode_rele", "_umi26_volume_reclaim"])
                events.extend((2 * batch + 1, name) for name in first)
                checks = second + by_mount if batch == 499 else second[:2]
                events.extend((2 * batch + 2, name) for name in checks)
            return tuple(events)
        else:
            lookup(True, [])
            lookup(False, create, [])
            lookup(False, acquire, create)
            first += ["_VNOP_READ"] + sector * 2 + ["_uiomove"]
            if sibling:
                first.append("_umi26_root_sibling")
                lookup(False, acquire, create)
                first += ["_VNOP_READ"] + sector + ["_uiomove"]
            first += ["_VNOP_READ"] + (sector * 2 if sibling else []) + ["_uiomove", "_VNOP_READ"]
        second += by_mount
    else:
        first += ["_vfs_fsremove"]
    return tuple((worker, name) for worker, group in enumerate((init, first, second)) for name in group)


ROOT_FORBIDDEN = ("_set_rootvnode", "_IOSecureBSDRoot", "_VFS_UNMOUNT", "_devfs_remove", "_bdevsw_remove")


def trace_points(m18, disk_probe=False, block_probe=False, volume_probe=False, root_probe=False,
                 sibling=False, tree=False, init_probe=False):
    if sum((sibling, tree, init_probe)) > int(root_probe):
        raise ValueError("select one root tree profile")
    if root_probe and not volume_probe:
        raise ValueError("root tracing requires the volume profile")
    if volume_probe and (not m18 or disk_probe or block_probe):
        raise ValueError("volume tracing requires its own M18 profile")
    if block_probe and (not m18 or disk_probe):
        raise ValueError("block tracing requires its own M18 profile")
    if disk_probe and not m18:
        raise ValueError("disk tracing requires M18")
    if not m18:
        return TRACE_POINTS
    targets = tuple(p.replace("_m17_", "_m18_") for p in TRACE_POINTS) + ("_machine_stack_handoff",)
    if root_probe:
        return targets + tuple(dict.fromkeys(name for _, name in root_events(2, sibling, tree, init_probe))) + ROOT_FORBIDDEN
    if volume_probe:
        return targets + ("_bdevsw_add", "_devfs_sinit", "_devfs_make_node", "_dev_findname",
                          "_umi26_volume_run", "_umi26_volume_read_sector", "_umi26_block_strategy",
                          "_buf_biodone", "_umi26_block_done", "_umi26_volume_check",
                          "_devfs_remove", "_bdevsw_remove", "_vfs_op_init", "_VFS_MOUNT",
                          "_vfs_setfsprivate", "_VFS_ROOT", "_VNOP_LOOKUP", "_VNOP_READ",
                          "_uiomove", "_VFS_UNMOUNT")
    if block_probe:
        return targets + ("_bdevsw_add", "_bdevsw_remove", "_umi26_block_submit",
                          "_umi26_block_strategy", "_buf_biodone", "_umi26_block_done",
                          "_umi26_block_check")
    return targets + ("_umi26_disk_read", "_umi26_disk_check") if disk_probe else targets


def trace_plugin(folder, kernel, qemu, nm, m18=False, disk_probe=False, block_probe=False, volume_probe=False,
                 apfs=False, root_probe=False, sibling=False, tree=False, init_probe=False):
    targets = trace_points(m18, disk_probe, block_probe, volume_probe, root_probe, sibling, tree, init_probe)
    version = subprocess.check_output([qemu, "--version"], text=True)
    if not version.startswith("QEMU emulator version 8.2."):
        raise ValueError("the optional instruction counter requires QEMU 8.2")
    symbols = {}
    for line in subprocess.check_output([nm, kernel], text=True).splitlines():
        fields = line.split()
        if len(fields) != 3 or fields[2] not in targets:
            continue
        name = fields[2]
        address = int(fields[0], 16)
        if name in symbols or address in symbols.values() or not 0xfffffff004000000 <= address < 2**64:
            raise ValueError("ambiguous or invalid trace address")
        symbols[name] = address
    if set(symbols) != set(targets):
        raise ValueError("missing scheduler trace targets")
    (folder / "targets.h").write_text("".join(
        f'{{"{name}", {symbols[name]:#x}ULL, 0}},\n' for name in targets))
    subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", "-I.",
                    f"-DTRACE_M18={int(m18)}", f"-DTRACE_DISK={int(disk_probe)}",
                    f"-DTRACE_BLOCK={int(block_probe)}", f"-DTRACE_VOLUME={int(volume_probe)}",
                    f"-DTRACE_ROOT={len(targets) - 11 if root_probe else 0}",
                    f"-DTRACE_APFS={int(apfs)}", "-o", "trace.so",
                    ROOT / "tests/umi26_tcg_m17.c"], cwd=folder, check=True)
    return ["-plugin", "./trace.so"]


def check_trace(output, irq, m18=False, disk_probe=False, block_probe=False, mode=None, volume_probe=False,
                apfs=False, root_probe=False, sibling=False, tree=False, init_probe=False):
    if root_probe and not apfs:
        raise ValueError("root tracing requires APFS")
    if apfs and not volume_probe:
        raise ValueError("APFS requires the volume profile")
    targets = trace_points(m18, disk_probe, block_probe, volume_probe, root_probe, sibling, tree, init_probe)
    label = "M18" if m18 else "M17"
    records = re.findall(rf"^{label}-TRACE (\w+) ([0-9]+)$", output.decode(errors="replace"), re.M)
    counts = {key: int(value) for key, value in records}
    if len(counts) != len(records) or set(counts) != set(targets) | {"missed"}:
        raise ValueError("missing or ambiguous execution counts")
    calls = 1200 if m18 else 600
    expected = (1, calls, 1, None, calls, calls, None, 0, 0, 0)
    switches = counts["_Switch_context"]
    if m18:
        expected += (None,)
        switches += counts["_machine_stack_handoff"]
    if disk_probe:
        expected += (153, 153)
    if block_probe:
        if mode not in (2, 7):
            raise ValueError("unknown block trace mode")
        requests = 144 if mode == 2 else 1
        expected += (2, 1) + (requests,) * 5
    if root_probe:
        events = root_events(mode, sibling, tree, init_probe)
        seen = tuple(x for x in output.splitlines() if x.startswith(b"ROOT-ORDER"))
        if seen != tuple(f"ROOT-ORDER {i} {name}".encode() for i, name in events):
            raise ValueError("root mount or path lookup order differs from expected execution")
        totals = Counter(name for _, name in events)
        expected += tuple(totals[k] for k in targets[11:])
    elif volume_probe:
        n = volume_requests(mode, apfs)
        if counts["_dev_findname"] < n + 4:
            raise ValueError("missing devfs lookup observations")
        expected += (2, 1, 1, None, 1, n, n, n, n, 1, 1, 1)
        mounted = int(mode == 2 if apfs else mode != 8)
        readable = int(mode == 2)
        expected += (1, 1, 2 * mounted, 4 * mounted, 5 * mounted,
                     3 * readable, 2 * readable, mounted)
    if (len(targets) != len(expected) or any(n is not None and counts[k] != n for k, n in zip(targets, expected)) or
            switches < calls or counts["missed"] or counts["_rtclock_intr"] < irq):
        raise ValueError(f"unexpected scheduler execution counts: {counts}")
    return counts


def _storage_fields(output, label):
    lines = re.findall(rb"^(?:DISK|BLOCK|VOLUME)\b[^\n]*\n?", output, re.M)
    if len(lines) != 1 or not re.fullmatch(label + rb"( [0-9A-F]{16}){8}\r+\n", lines[0]):
        raise ValueError("missing or ambiguous storage record")
    return tuple(int(v, 16) for v in lines[0].split()[1:])


def volume_requests(mode, apfs=False, tree=False, init_probe=False):
    if mode not in (2, 8, 9):
        raise ValueError("unknown volume mode")
    if init_probe:
        if not apfs or tree:
            raise ValueError("init probe requires its own APFS layout")
        return {2: 32, 8: 2, 9: 19}[mode]
    if tree:
        if not apfs:
            raise ValueError("tree probe requires APFS")
        return {2: 4175, 8: 2, 9: 175}[mode]
    if apfs:
        return {2: 21, 8: 2, 9: 19}[mode]
    return {2: 7, 8: 3, 9: 5}[mode]


def volume_record(output, mode, apfs=False, root_probe=False, sibling=False, tree=False, init_probe=False):
    if root_probe and not apfs:
        raise ValueError("root receipts require APFS")
    if sum((sibling, tree, init_probe)) > int(root_probe):
        raise ValueError("invalid root tree receipt profile")
    values = _storage_fields(output, b"VOLUME")
    count = volume_requests(mode, apfs, tree, init_probe)
    length = 5000 if mode == 2 else 0
    status = 0 if mode == 2 else 14 if apfs else mode
    magic = 0x21544f4f52494d55 if root_probe else 0x21534656494d55
    extra = 4096 if sibling and mode == 2 else 0
    if extra:
        count += 3
    expected = (magic, status, 255, count, count, count * 4096,
                length + extra, sum(65 + i % 26 for i in range(length)) + extra * ord("X"))
    if tree:
        files = 2000 if mode == 2 else 0
        total = sum(sum(f"file {i:04d}\n".encode("ascii")) for i in range(files)) * 450
        expected = (magic, status, 255, count, count, count * 4096, files * 4500, total)
    if init_probe:
        length, total = (50096, 105869) if mode == 2 else (0, 0)
        expected = (magic, status, 255, count, count, count * 4096, length, total)
    if values != expected:
        raise ValueError(f"volume result disagrees with test case {mode}: {values}")
    return values[1:]


def block_record(output, mode):
    """A simulated early detach must also close and release its slot."""
    values = _storage_fields(output, b"BLOCK")
    total = 4096 * sum(n * (17 - n) for n in range(1, 17))
    expected = {
        2: (0, 255, 144, 136, 8, total, 144),
        7: (7, 255, 1, 1, 0, 4096, 1),
    }
    if mode not in expected or values != (0x214b4c42494d55, *expected[mode]):
        raise ValueError(f"block result disagrees with test case {mode}: {values}")
    return values[1:]


def disk_record(output, mode):
    """Require one complete and independent disk record, including all negative cases."""
    values = _storage_fields(output, b"DISK")
    total = 4096 * sum(n * (17 - n) for n in range(1, 17))
    expected = {
        2: (0, 136, 17, total, 153, 153, 0),
        5: (1, 135, 17, total - 4096, 153, 153, 1),
        6: (2, 136, 16, total, 153, 153, 139),
    }
    if mode not in expected or values != (0x214b534944494d55, *expected[mode]):
        raise ValueError(f"disk result disagrees with test case {mode}: {values}")
    return values[1:]


def scheduler_record(output, expected):
    records = re.findall(rb"SCHED ([^\r\n]*)\r", output)
    if len(records) != 1 or not re.fullmatch(rb"[0-9A-F]{2}( [0-9A-F]{8}){3} [0-9A-F]{2}", records[0]):
        raise ValueError("invalid QEMU scheduler record")
    values = tuple(int(field, 16) for field in records[0].split())
    flags, interrupts, ticks, timers, entries = values
    if expected in (b"00-6-1", b"26-6-0"):
        if not interrupts or timers != interrupts:
            raise ValueError("inconsistent scheduler interrupt counts")
        if expected == b"00-6-1":
            if flags != 255 or entries != 1 or not 960000 <= ticks < 19200000:
                raise ValueError("incomplete worker wakeup")
        elif flags != 143 or entries or ticks:
            raise ValueError("did not observe the queued worker timing out")
    elif any(values):
        raise ValueError("worker data before CPU start")
    return values


def sustained_record(output, expected, soak, m18=False, volume_probe=False):
    records = re.findall(rb"ROUNDS ([^\r\n]*)\r", output)
    if len(records) != 1 or not re.fullmatch(rb"[0-9A-F]{16}( [0-9A-F]{16}){4}", records[0]):
        raise ValueError("invalid QEMU round statistics")
    values = tuple(int(field, 16) for field in records[0].split())
    duration, monitored, interrupts, switches, late = values
    n = int(expected[-3:])
    hz = 19200000
    scale = 5 if soak else 1
    if m18:
        minimum = n * (hz // (2 if soak else 20))
        budget = (330 if soak else 60) * hz
        if volume_probe and n:
            minimum += 9 * (hz // 20)
            budget += 9 * (hz // 20)
    else:
        minimum = sum((1 + i % 3) * scale * (hz // 20) for i in range(n))
        budget = (scale * 60 + 30) * hz
    if not n and any(values):
        raise ValueError("early failure touched the scheduler")
    if n and (not minimum <= duration <= monitored < budget or
              switches < n or interrupts < n or
              (not m18 and late > duration - minimum) or late >= 2 * hz or
              (m18 and (duration >= budget - 5 * hz or
                        late > max(hz // (4 if soak or volume_probe else 40) - 1, duration - minimum)))):
        raise ValueError("inconsistent QEMU round statistics")
    if expected.startswith(b"28-") and monitored - duration < 5 * hz:
        raise ValueError("premature stall timeout")
    if expected.startswith(b"26-") and monitored - duration < 2 * hz:
        raise ValueError("missing worker timeout")
    return values


def probe(umi, firmware, kernel, qemu, nm, quick=False, m13=False, m14=False, m15=False, m16=False,
          m17=False, soak=False, trace_workers=False, m18=False, disk_probe=False, block_probe=False, volume_probe=False,
          apfs=False, root_probe=False):
    if root_probe and not (apfs and trace_workers):
        raise ValueError("root probe requires --apfs and --trace-workers")
    if apfs and not volume_probe:
        raise ValueError("APFS requires --volume-probe")
    if volume_probe and (not m18 or disk_probe or block_probe or soak):
        raise ValueError("volume probe requires its own short paired M18 profile")
    if block_probe and (not m18 or disk_probe or soak):
        raise ValueError("block probe requires its own short paired M18 profile")
    if disk_probe and (not m18 or soak):
        raise ValueError("disk probe requires the short paired M18 profile")
    if trace_workers and not ((m17 or m18) and (quick or soak or disk_probe or block_probe or volume_probe)):
        raise ValueError("trace a single scheduler case using --quick or --soak")
    if soak and not (m17 or m18):
        raise ValueError("soak is only supported by M17 and M18 paired images")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "efi.h").write_bytes(pinned(umi / "devices/xiaomi-mi-10/loader/efi.h"))
        (folder / "fat/EFI/BOOT").mkdir(parents=True)
        stage(folder, kernel, nm, virtual=True, m13=m13, m14=m14, m15=m15, m16=m16,
              m17=m17, m18=m18, disk_probe=disk_probe, block_probe=block_probe, volume_probe=volume_probe)
        sibling = tree = init_probe = False
        if volume_probe:
            names = subprocess.check_output([nm, kernel], text=True).splitlines()
            has_apfs = any(line.split()[-1:] == ["_umi26_volume_apfs"] for line in names)
            has_root = any(line.split()[-1:] == ["_umi26_volume_root_init"] for line in names)
            sibling = any(line.split()[-1:] == ["_umi26_root_sibling"] for line in names)
            tree = any(line.split()[-1:] == ["_umi26_volume_tree_paths"] for line in names)
            init_probe = any(line.split()[-1:] == ["_umi26_volume_init_read"] for line in names)
            if has_root != root_probe or sum((tree, sibling, init_probe)) > int(has_root):
                raise ValueError("root probe and private mount profiles are not interchangeable")
            if has_apfs != apfs:
                raise ValueError("APFS/FAT12 test disk does not match the requested profile")
        plugin = (trace_plugin(folder, kernel, qemu, nm, m18, disk_probe, block_probe, volume_probe, apfs, root_probe, sibling, tree, init_probe)
                  if trace_workers else [])
        compiler = ["clang", "--target=aarch64-unknown-windows", "-ffreestanding", "-fshort-wchar",
                    "-mgeneral-regs-only", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                    "-I", ".", "-I", ROOT / "loader", "-I", ROOT / "kernel",
                    "-c", ROOT / "tests/umi26_efi_m12.c", "-o", "m12.obj"]
        cases = [("6G", 0xa1000000, b"00-4"), ("2G", 0xa1000000, b"02-0"),
                 ("6G", 0x140000000, b"02-0"), ("6G", 0xa1000000, b"20-0"),
                 ("6G", 0xa1000000, b"16-4")]
        if m13:
            compiler.append("-DUMI26_M13")
            # M13 has no hold flag. Inject after real CPU_OFF in the EFI harness.
            cases[-1:] = [("6G", 0xa1000000, b"21-4"), ("6G", 0xa1000000, b"17-4")]
        if m14:
            compiler.append("-DUMI26_M14")
            cases = [("6G", 0xa1000000, b"00-5-1"), ("6G", 0xa1000000, b"23-5-0"),
                     ("2G", 0xa1000000, b"02-0-0"), ("6G", 0x140000000, b"02-0-0"),
                     ("6G", 0xa1000000, b"20-0-0")]
        if m15:
            compiler.append("-DUMI26_M15")
            cases = [("6G", 0xa1000000, b"00-5-5"), ("6G", 0xa1000000, b"23-5-2"),
                     ("6G", 0xa1000000, b"25-5-2"), ("6G", 0xa1000000, b"25-5-5"),
                     ("2G", 0xa1000000, b"02-0-0"), ("6G", 0x140000000, b"02-0-0"),
                     ("6G", 0xa1000000, b"20-0-0")]
        if m16:
            compiler.append("-DUMI26_M16")
            cases = [("6G", 0xa1000000, b"00-6-1"), ("6G", 0xa1000000, b"26-6-0"),
                     ("2G", 0xa1000000, b"02-0-0"), ("6G", 0x140000000, b"02-0-0"),
                     ("6G", 0xa1000000, b"20-0-0")]
        profile = b"M16" if m16 else b"M15" if m15 else b"M14" if m14 else b"M13" if m13 else b"M12"
        if m17 or m18:
            profile = b"M18" if m18 else b"M17"
            compiler.append("-DUMI26_" + profile.decode())
            cases = [("6G", 0xa1000000, b"00-6-600")]
            if soak:
                compiler.append("-DSCHED_SOAK")
                if m17:
                    compiler.extend(["-DM17_SOAK", "-DSCHED_MODE=2"])
            else:
                if m18:
                    compiler.append("-DM18_SHORT")
                cases += [("6G", 0xa1000000, b"26-6-007"), ("6G", 0xa1000000, b"26-6-007"),
                          ("6G", 0xa1000000, b"28-6-007"), ("2G", 0xa1000000, b"02-0-000"),
                          ("6G", 0x140000000, b"02-0-000"), ("6G", 0xa1000000, b"20-0-000"),
                          ("6G", 0xa1000000, b"27-6-600")]
        modes = (2, 8, 9) if volume_probe else (2, 7) if block_probe else (2, 5, 6) if disk_probe else ()
        if modes:
            compiler.append("-DUMI26_VOLUME_PROBE" if volume_probe else
                            "-DUMI26_BLOCK_PROBE" if block_probe else "-DUMI26_DISK_PROBE")
            cases = [("6G", 0xa1000000, b"00-6-600")] * len(modes)
        faults = iter((1, 3))
        for index, (size, base, expected) in enumerate(cases[:1] if quick else cases):
            (folder / "seed.bin").write_bytes(os.urandom(256))
            flags = ["-DM12_NO_RNG"] if expected.startswith(b"20-0") else []
            mode = modes[index] if modes else None
            if modes:
                flags.append(f"-DSCHED_MODE={mode}")
            elif m18 and not soak and expected.endswith(b"-600"):
                flags.append("-DSCHED_MODE=2")
            if expected == b"26-6-007":
                flags.append(f"-DSCHED_MODE={next(faults)}")
            if expected == b"28-6-007":
                flags.append("-DSCHED_MODE=4")
            if expected == b"27-6-600":
                flags.append("-DSCHED_CORRUPT")
            if expected == b"26-6-0":
                flags.append("-DM16_LATE_CALL")
            if expected == b"23-5-2":
                flags.append("-DM15_MASK_THIRD")
            if expected == b"25-5-2":
                flags.append("-DM15_WITHHOLD_ACK")
            if expected == b"25-5-5":
                flags.append("-DM15_CORRUPT_RECORD")
            if expected == b"23-5-0":
                flags.append("-DM14_MASK_TIMER")
            if expected == b"16-4":
                flags.append("-DM12_SIMULATE_STALLED_EXIT")
            if expected == b"21-4":
                flags.append("-DM13_LOST_SAMPLE")
            if expected == b"17-4":
                flags.append("-DM13_UNKNOWN_AFFINITY")
            subprocess.run([*compiler, *flags], cwd=tmp, check=True)
            subprocess.run(["lld-link", "/nodefaultlib", "/entry:efi_main",
                            "/subsystem:efi_application", f"/base:{base:#x}", "/timestamp:0",
                            "/out:fat/EFI/BOOT/BOOTAA64.EFI", "m12.obj"], cwd=tmp, check=True)
            run = subprocess.run([qemu, *plugin, "-nodefaults", "-machine", "virt,gic-version=3",
                                  "-smp", "8,clusters=8,cores=1,threads=1",
                                  "-cpu", "cortex-a76,cntfrq=19200000", "-accel", "tcg", "-m", size,
                                  "-display", "none", "-nic", "none", "-monitor", "none",
                                  "-serial", "stdio", "-bios", firmware.resolve(),
                                  "-drive", "if=none,format=raw,file=fat:ro:fat,readonly=on,id=esp",
                                  "-device", "virtio-blk-pci,drive=esp", "-no-reboot"],
                                 cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE if plugin else None,
                                 check=True, timeout=390 if soak else 140 if m17 else 100)
            frames = re.findall(b"UMI26-" + profile + rb"=([^\r\n]*)", run.stdout)
            if m13 and len(frames) == 1 and re.fullmatch(rb"\d\d-\d-[\dA-F]{2}", frames[0]):
                flags = int(frames[0][-2:], 16)
                if (expected == b"00-4" and flags & 0x11 == 0x11) or (expected != b"00-4" and not flags):
                    expected += frames[0][-3:]
            if m16:
                print("flags, IRQ delta, ticks, XNU timer delta, worker entries:",
                      *scheduler_record(run.stdout, expected), flush=True)
            if soak and run.stdout.count(b"SCHED WATCHDOG 360") != 1:
                raise ValueError("missing bounded QEMU firmware watchdog")
            if frames != [expected] or (m13 and len(expected) != 7):
                raise ValueError(f"unexpected {profile} results: {frames}, expected {expected}")
            if m17 or m18:
                values = sustained_record(run.stdout, expected, soak, m18, volume_probe)
                print("duration, monitored, IRQ, boot switches, max lateness (19.2 MHz ticks):",
                      *values, *flags, flush=True)
                if disk_probe:
                    print("Disk status, reads, rejects, bytes, read calls, checks, first error:",
                          *disk_record(run.stdout, mode), flush=True)
                if block_probe:
                    print("Block status, flags, requests, reads, rejects, bytes, completions:",
                          *block_record(run.stdout, mode), flush=True)
                if volume_probe:
                    print("Volume status, flags, requests, completions, sector bytes, file bytes, sum:",
                          *volume_record(run.stdout, mode, apfs, root_probe, sibling, tree, init_probe), flush=True)
                if plugin:
                    counts = check_trace(run.stderr, values[2], m18, disk_probe, block_probe, mode,
                                         volume_probe, apfs, root_probe, sibling, tree, init_probe)
                    print("Execution counts", counts, flush=True)
            print(f"PASS QEMU EDK2 {size}, EFI base {base:#x}, {profile.decode()} {expected.decode()}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--umi", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True)
    parser.add_argument("--kernel", type=Path, required=True, help="local --paired standalone .macho")
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--quick", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    storage = parser.add_mutually_exclusive_group()
    storage.add_argument("--disk-probe", action="store_true",
                         help="paired M18 synthetic disk, including failures unless --quick")
    storage.add_argument("--volume-probe", action="store_true",
                         help="devfs and VFS dispatch test with two fault cases unless --quick")
    parser.add_argument("--root-probe", action="store_true", help="expect the isolated XNU root mount profile")
    parser.add_argument("--apfs", action="store_true", help="expect the APFS version of --volume-probe")
    storage.add_argument("--block-probe", action="store_true",
                         help="paired M18 block device, including early detach unless --quick")
    parser.add_argument("--trace-workers", action="store_true", help="count actual worker entries on QEMU 8.2")
    parser.add_argument("--soak", action="store_true", help="five-minute M17 or M18 QEMU test")
    mode.add_argument("--m18", action="store_true", help="600 pairs of alternating XNU worker calls")
    mode.add_argument("--m17", action="store_true", help="600 scheduled wakeups and recovery")
    mode.add_argument("--m16", action="store_true", help="XNU delayed worker and scheduler return")
    mode.add_argument("--m15", action="store_true", help="five IRQs with per-pulse acknowledgement")
    mode.add_argument("--m14", action="store_true", help="paired XNU one-shot IRQ test")
    mode.add_argument("--m13", action="store_true", help="paired XNU with read-only GIC check")
    opts = parser.parse_args()
    probe(opts.umi, opts.firmware, opts.kernel, opts.qemu, opts.nm, opts.quick, opts.m13, opts.m14, opts.m15, opts.m16,
          opts.m17, opts.soak, opts.trace_workers, opts.m18, opts.disk_probe, opts.block_probe, opts.volume_probe, opts.apfs, opts.root_probe)
