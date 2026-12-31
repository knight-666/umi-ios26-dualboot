"""Partially link one offline ARM64 UMI object, then compare two strict links.

Run in the existing local UMI experiment directory. Never package the result.
"""
import argparse
from collections import Counter
from pathlib import Path
import subprocess
import sys

if __package__:
    from .umi_rng_provider import build_provider
    from .ram_executable import standalone
    from .umi_touch import OBJECTS as TOUCH
    from .link_gaps import unresolved
    from .report_umi_xnu import EXTRA, arm64_kind
else:
    from umi_rng_provider import build_provider
    from ram_executable import standalone
    from umi_touch import OBJECTS as TOUCH
    from link_gaps import unresolved
    from report_umi_xnu import EXTRA, arm64_kind

BOARD = ("umi26_early.o", "umi26_board.o")
RUNTIME = ("firehose/firehose_buffer.o", "pthread/pthread_kern_init.o",
           "pthread/pthread_kern_support.o", "pthread/pthread_kern_synch.o")
ARITY = {"-e": 1, "-sectalign": 3, "-sectcreate": 3, "-segprot": 3,
         "-pagezero_size": 1, "-version_load_command": 0, "-function_starts": 0,
         "-headerpad": 1, "-pie": 0, "-static": 0, "-segaddr": 2, "-image_base": 1,
         "-rename_section": 4, "-rename_segment": 2, "-segment_order": 1,
         "-exported_symbols_list": 1, "-alias_list": 1}


def linker_options(build):
    # Reuse the local link layout, not the compiler command or SDK search paths.
    text = (build / ".LDFLAGS").read_bytes().replace(b"\0", b" ").decode()
    args, counts = [], Counter()
    for flag in text.split():
        if flag == "-Wl,-force_load,/System/Library/KernelSupport/libUMI.os.RELEASE.a":
            continue  # Missing in the reference experiment. No substitute is supplied.
        if not flag.startswith("-Wl,"):
            continue
        option, *values = flag.split(",")[1:]
        if ARITY.get(option) != len(values) or any(not v or v.startswith(("-", "@")) for v in values):
            raise ValueError(f"unexpected linker option {option}")
        counts[option] += 1
        if option in ("-exported_symbols_list", "-alias_list", "-sectcreate"):
            name = {"-exported_symbols_list": "all-kpi.exp", "-alias_list": "all-alias.exp",
                    "-sectcreate": "symbolsets.plist"}[option]
            if not (option == "-sectcreate" and values[-1] == "/dev/null"):
                if Path(values[-1]) != build / name:
                    raise ValueError(f"unexpected {option} input")
        if option == "-e" and values != ["__start"]:
            raise ValueError("unexpected kernel entry")
        args.extend([option, *values])
    for option in ("-e", "-static", "-exported_symbols_list", "-alias_list", "-image_base"):
        if counts[option] != 1:
            raise ValueError(f"expected one {option}")
    return args


def with_buttons(paths, build, board, touch=False):
    original = build / "bsd/RELEASE/bsd_init.o"
    if paths.count(original) != 1 or any(p.name in ("umi26_buttons.o", *TOUCH) for p in paths):
        raise ValueError("expected one original BSD init and no prior UMI input drivers")
    result = [board / "bsd_init.o" if p == original else p for p in paths]
    result.append(board / "umi26_buttons.o")
    if touch:
        result.extend(board / name for name in TOUCH)
    return result


PLATFORM_CALLS = {"_ml_device_is_prod_fused", "_ml_enable_monitor", "_sart_bootstrap"}


def platform_baseline(before):
    if {name for name, (_, direct) in before.items() if direct} != PLATFORM_CALLS:
        raise ValueError("expected the three original direct references")
    if any(before[name][0] for name in PLATFORM_CALLS):
        raise ValueError("platform test must not drop an export requirement")
    return {name: info for name, info in before.items() if name not in PLATFORM_CALLS}


def inputs(lab, build, source, board, runtime, buttons=False, touch=False, platform=None):
    paths = [Path(line) for line in source.read_text().splitlines()]
    if not paths or any(not p.is_absolute() or not p.resolve().is_relative_to(lab) for p in paths):
        raise ValueError("expected a trusted local file list")
    for name in BOARD:
        original = build / "pexpert/RELEASE" / name
        if paths.count(original) != 1:
            raise ValueError(f"expected one {name}")
        paths[paths.index(original)] = board / name
    if buttons or touch:
        paths = with_buttons(paths, build, board, touch)
    if platform:
        original = build / "bsd/RELEASE/kern_mib.o"
        if paths.count(original) != 1 or any(p.name == "umi26_platform.o" for p in paths):
            raise ValueError("expected the original BSD platform query")
        paths[paths.index(original)] = platform.resolve() / "kern_mib.o"
        original = build / "osfmk/RELEASE/start.o"
        if paths.count(original) != 1 or any(p.name == "umi26_live.o" for p in paths):
            raise ValueError("expected the original cold boot entry")
        paths[paths.index(original)] = platform.resolve() / "start.o"
        scheduler = platform.resolve() / "startup.o"
        service = platform.resolve() / "IOService.o"
        if scheduler.exists() != service.exists():
            raise ValueError("incomplete diskless scheduler profile")
        block = platform.resolve() / "umi26_block.o"
        if block.exists():
            if not scheduler.exists() or block.is_symlink():
                raise ValueError("BSD disk test requires a scheduler and local probe object")
            paths.append(block)
        if scheduler.exists():
            original = build / "osfmk/RELEASE/startup.o"
            if paths.count(original) != 1:
                raise ValueError("expected one original startup.o")
            paths[paths.index(original)] = scheduler
            original = lab / "rebuilt-1/iokit/RELEASE/IOService.cpo"
            if paths.count(original) != 1:
                raise ValueError("expected one rebuilt IOService unit")
            paths[paths.index(original)] = service
        for original, replacement in (
                (board / "umi26_early.o", "umi26_early.o"),
                (build / "bsd/RELEASE/kern_trustcache.o", "kern_trustcache.o"),
                (build / "osfmk/RELEASE/machine_routines.o", "machine_routines.o"),
                (build / "pexpert/RELEASE/pe_fiq.o", "umi26_irq.o")):
            if paths.count(original) != 1:
                raise ValueError(f"expected one original {original.name}")
            paths[paths.index(original)] = platform.resolve() / replacement
        paths.append(platform.resolve() / "umi26_live.o")
        paths.append(platform.resolve() / "umi26_trust.o")
        paths.append(platform.resolve() / "umi26_platform.o")
    paths.extend(build / name for name in EXTRA)
    paths.extend(runtime / name for name in RUNTIME)
    if (len({p.resolve() for p in paths}) != len(paths) or
            any(arm64_kind(p) != 1 or "\n" in str(p) for p in paths)):
        raise ValueError("expected unique ARM64 Mach-O objects")
    return paths


def profile(log):
    return {symbol: (export, bool(callers)) for symbol, (export, callers) in unresolved(log).items()}


def link(args):
    lab = Path.cwd().resolve()
    build = lab / "release/BUILD/obj/RELEASE_ARM64_UMI"
    flags = linker_options(build)
    board = args.board.resolve()
    items = inputs(lab, build, args.filelist, board, args.runtime.resolve(),
                   args.buttons, args.touch, args.ram_platform)
    expected = profile(args.baseline) if args.baseline else None
    if args.ram_platform:
        if not expected or not args.touch:
            raise ValueError("the RAM platform experiment requires --touch and --baseline")
        expected = platform_baseline(expected)
    if args.buttons or args.touch:
        refs = subprocess.check_output([args.nm, "-u", board / "bsd_init.o"], text=True)
        if "_umi26_buttons_start" not in refs.split():
            raise ValueError("BSD init does not reference the UMI buttons entry point")
        if ("_umi26_touch_start" in refs.split()) != args.touch:
            raise ValueError("touch selection does not match BSD startup")
        if args.touch:
            refs = subprocess.check_output([args.nm, "-u", board / "umi26_touch.o"], text=True)
            if not {"_umi_rpmh_vreg_enable", "_umi_touch_boost_enable"} <= set(refs.split()):
                raise ValueError("missing UMI touch power calls")
    out = args.output.resolve()
    if args.common_crypto and not args.ram_platform:
        raise ValueError("the common provider is only for the RAM platform diagnostic")
    out.mkdir(exist_ok=False)
    if args.common_crypto:
        provider = build_provider(args.common_crypto, lab / "release", out / "provider")
        if (len(provider) != 4 or any(arm64_kind(p) != 1 for p in provider)
                or {p.name for p in provider} & {p.name for p in items}):
            raise ValueError("incomplete or duplicate common provider")
        items.extend(provider)
    manifest = out / "objects.list"
    manifest.write_text("".join(f"{p}\n" for p in items))
    core = out / "umi-core.o"
    ld = [args.ld, "-arch", "arm64"]
    with (out / "partial.log").open("xb") as log:
        subprocess.run(ld + ["-r", "-filelist", manifest, "-o", core],
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    if arm64_kind(core) != 1:
        raise ValueError("expected a relocatable ARM64 core")
    defs = subprocess.check_output([args.nm, "-gU", core], text=True)
    names = {line.split()[-1] for line in defs.splitlines() if line.strip()}
    selectors = names & {"_darwin_board", "_hakios_board"}
    if len(selectors) != 1 or not {"__start", "_umi26_check_early", "_arm_vm_init"} <= names:
        raise ValueError("incomplete UMI kernel object")
    if args.ram_platform and (not {"_ml_enable_monitor", "_sart_bootstrap"} <= names or
                              "_ml_device_is_prod_fused" in names):
        raise ValueError("unexpected UMI platform definitions")
    if (args.buttons or args.touch) and not {"_hakios_board", "_hakios_buttons_init", "_umi26_buttons_start",
                             "_umi26_button_read", "_hakios_board_has"} <= names:
        raise ValueError("incomplete UMI button driver")
    if args.touch and not {"_umi26_touch_start", "_umi_touch_init", "_umi26_touch_read",
                           "_umi_rpmh_vreg_enable", "_umi_touch_boost_enable",
                           "_hakios_spmi_lock", "_hakios_spmi_unlock"} <= names:
        raise ValueError("incomplete UMI touch driver")
    print(f"Partial link: {len(items)} inputs, {core.stat().st_size} bytes, {selectors.pop()}. "
          "MH_OBJECT only; not bootable.", flush=True)
    reports = []
    for label, sources in (("direct", ["-filelist", manifest]), ("combined", [core])):
        report = out / (label + ".log")
        with report.open("xb") as log:
            r = subprocess.run(ld + ["-ios_version_min", "16.5", *flags, "-o",
                                     out / (label + ".diagnostic"), *sources],
                               stdout=log, stderr=subprocess.STDOUT, cwd=build)
        if not r.returncode:
            raise ValueError("link behavior changed; review the local result separately")
        gaps = profile(report)
        print(f"{label}: {len(gaps)} missing, {sum(direct for _, direct in gaps.values())} directly referenced.")
        reports.append(gaps)
    if reports[0] != reports[1]:
        raise ValueError("partial link changed the unresolved symbol profile")
    if expected is not None and reports[0] != expected:
        raise ValueError("unresolved symbols differ from baseline")
    if args.ram_platform:
        print("Three direct dependencies resolved in RAM experiment. Export requirements unchanged.")
        if len(expected) != 67 or any(info != (True, False) for info in expected.values()):
            raise ValueError("expected 67 export-only gaps before standalone test")
        standalone(ld, args.nm, build, out, flags, manifest, core)
    print("The two full KPI links still fail.")
    return 3


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("filelist", "board", "runtime", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--ld", required=True, help="trusted Theos ld64")
    parser.add_argument("--nm", default="llvm-nm")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--buttons", action="store_true", help="use build_umi_buttons.py outputs")
    parser.add_argument("--touch", action="store_true", help="include UMI touch, power and buttons")
    parser.add_argument("--ram-platform", type=Path, help="offline UMI platform object directory")
    parser.add_argument("--common-crypto", type=Path, help="pinned common crypto/ source directory, offline only")
    try:
        sys.exit(link(parser.parse_args()))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
