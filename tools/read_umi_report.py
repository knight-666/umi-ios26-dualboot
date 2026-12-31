"""Read a U6 or M7 through M18 report and observe Android recovery. Never initiate a boot."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

REPORT = re.compile(r"(?:\(bootloader\)\s*)?umi26-report:\s*U6-([1-8]\d\d)-([0-3X])-([0-3X])")
COMMAND = ("-s", "UMI26U06", "getvar", "umi26-report")
MEMORY = ("-s", "UMI26M07", "getvar", "umi26-report")
EXCHANGE = ("-s", "UMI26M08", "getvar", "umi26-report")
MMU = ("-s", "UMI26M10", "getvar", "umi26-report")
HANDOFF = ("-s", "UMI26M11", "getvar", "umi26-report")
M12 = ("-s", "UMI26M12", "getvar", "umi26-report")
M13 = ("-s", "UMI26M13", "getvar", "umi26-report")
M14 = ("-s", "UMI26M14", "getvar", "umi26-report")
M15 = ("-s", "UMI26M15", "getvar", "umi26-report")
M16 = ("-s", "UMI26M16", "getvar", "umi26-report")
M17 = ("-s", "UMI26M17", "getvar", "umi26-report")
M18 = ("-s", "UMI26M18", "getvar", "umi26-report")
HEARTBEAT = ("-s", "UMI26M09", "getvar", "umi26-report")
MEMORY_STATUS = ("reserved, verified and released", "unusable firmware memory map",
                 "target range unavailable", "allocation failed", "unexpected allocation address",
                 "ownership not confirmed", "release failed", "restoration not confirmed", "not run")


def decode(value):
    if value == "X":
        return None
    return {"address_reported": bool(int(value) & 1), "generic_reported": bool(int(value) & 2)}


def parse_report(text):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    match = REPORT.fullmatch(lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError("missing, ambiguous or invalid U6 response")
    code, core0, core7 = match.groups()
    if (int(code) // 100 in (1, 2, 5, 6, 7) and code[1:] != "00" or
            (code != "100" and core7 != "X") or
            (code == "200" and core0 != "X")):
        raise ValueError("inconsistent U6 response")
    return {"diagnostic": "U6", "status": int(code), "core7_cycle_ok": code == "100",
            "core0": decode(core0), "core7": decode(core7),
            "scope": "ISAR1 only. Does not establish arm64e support or Android recovery."}


def parse_memory(text):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    match = re.fullmatch(r"(?:\(bootloader\)\s*)?umi26-report:\s*M7-([0-8])", lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError("missing, ambiguous or invalid M7 response")
    status = int(match[1])
    return {"diagnostic": "M7", "status": status, "reservation_ok": status == 0,
            "requested_mib": 2048, "result": MEMORY_STATUS[status],
            "scope": "UEFI reservation only. No XNU execution or RAM pattern test."}


def parse_exchange(text):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    pattern = r"(?:\(bootloader\)\s*)?umi26-report:\s*M8-(0[0-8]|1[0-8])-([0-3])"
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError("missing, ambiguous or invalid M8 response")
    status, rounds = map(int, match.groups())
    if ((status in (0, 16) and rounds != 3) or
            (status in (1, 2, 3, 4, 5, 8, 10, 11, 12, 13) and rounds) or
            (status in (6, 7, 17) and rounds not in (0, 3)) or
            (status in (14, 15, 18) and rounds == 3)):
        raise ValueError("inconsistent M8 status and round count")
    reasons = ("wrong platform", "core busy", "non-identity mapping", "CPU_ON rejected",
               "reply timeout", "invalid response", "shutdown timeout", "affinity query failed",
               "input readback failed")
    return {"diagnostic": "M8", "status": status, "rounds": rounds, "exchange_ok": status == 0,
            "result": MEMORY_STATUS[status] if status < 9 else reasons[status - 10],
            "scope": "Three samples in a 2048 MiB window. No XNU execution."}


def parse_heartbeat(text):
    return _beats(text, "M9")


def parse_mmu(text):
    return _beats(text, "M10")


def parse_handoff(text):
    return _beats(text, "M11")


def _beats(text, profile):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    pattern = rf"(?:\(bootloader\)\s*)?umi26-report:\s*{profile}-(0[0-8]|1[0-8])-([0-5])"
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError(f"missing, ambiguous or invalid {profile} response")
    status, beats = map(int, match.groups())
    if profile in ("M10", "M11") and status == 18:
        if beats not in (0, 5):
            raise ValueError(f"inconsistent {profile} table readback")
    elif ((status in (0, 16) and beats != 5) or
            (status in (6, 7, 17) and beats not in (0, 5)) or
            (status == 14 and beats == 5) or
            (status not in (0, 6, 7, 14, 15, 16, 17) and beats)):
        raise ValueError(f"inconsistent {profile} status and heartbeat count")
    reasons = ("wrong platform", "core busy", "non-identity mapping", "CPU_ON rejected",
               "heartbeat timeout", "invalid heartbeat or exit", "shutdown timeout",
               "affinity query failed", "program or mailbox readback failed")
    result = "RAM program verified, five beats, CPU 7 off and pages released" if status == 0 else (
        MEMORY_STATUS[status] if status < 9 else reasons[status - 10])
    if profile == "M11":
        if status == 0:
            result = ("High VA, synthetic boot arguments and device tree verified, five cached beats, "
                      "CPU 7 off and pages released")
        elif status == 15:
            result = "exception or invalid handoff, heartbeat or exit"
        elif status == 18:
            result = "program, mailbox, page table or handoff readback failed"
    elif profile == "M10":
        if status == 0:
            result = "16 KiB virtual execution, five beats, MMU restored, CPU 7 off and pages released"
        elif status == 18:
            result = "program, mailbox or page table readback failed"
    return {"diagnostic": profile, "status": status, "beats": beats, "heartbeat_ok": status == 0,
            "result": result, "scope": "Fixed ARM64 program only. No XNU execution."}


def parse_m12(text):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    pattern = r"(?:\(bootloader\)\s*)?umi26-report:\s*M12-(0[0-8]|1[0-9]|20)-([0-4])"
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError("missing, ambiguous or invalid M12 response")
    return _xnu_result("M12", int(match[1]), int(match[2]))


def parse_m13(text):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    pattern = r"(?:\(bootloader\)\s*)?umi26-report:\s*M13-(0[0-8]|1[0-9]|2[01])-([0-4])-([0-9A-F]{2})"
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError("missing, ambiguous or invalid M13 response")
    status, stage, flags = int(match[1]), int(match[2]), int(match[3], 16)
    if (flags & 0x80 and not flags & 0x20) or (status == 0 and flags & 0x11 != 0x11):
        raise ValueError("inconsistent M13 observation flags")
    result = _xnu_result("M13", status, stage)
    result["flags"] = flags
    result["observations"] = {
        "cpu7_redistributor_found": bool(flags & 0x01),
        "gicd_group1_are_ready": bool(flags & 0x02),
        "waker_awake": bool(flags & 0x04),
        "sre_available": bool(flags & 0x08),
        "counter_advanced": bool(flags & 0x10),
        "virtual_timer_enabled": bool(flags & 0x20),
        "virtual_timer_masked": bool(flags & 0x40),
        "virtual_timer_condition_met": bool(flags & 0x80),
    }
    if status == 0:
        result["result"] = "Stage 4 read-only observation complete, CPU 7 frame found and counter advanced"
    result["scope"] = "Read-only GIC and timer snapshot. Does not establish interrupt delivery or iOS startup."
    return result


def _timer_result(text, profile, target):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    pattern = rf"(?:\(bootloader\)\s*)?umi26-report:\s*{profile}-(0[0-8]|1[0-9]|2[02345])-([0-5])-([0-5])"
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError(f"missing, ambiguous or invalid {profile} response")
    status, stage, count = map(int, match.groups())
    if ((profile == "M14" and (count > 2 or status == 25)) or (count and stage != 5) or
            (status == 0 and count != target) or (status == 22 and stage != 4) or
            (status in (23, 25) and stage != 5) or (status == 24 and stage < 4)):
        raise ValueError(f"inconsistent {profile} status, stage or count")
    result = _xnu_result(profile, status, stage)
    result["irq_ok"] = status == 0
    return result, count


def parse_m14(text):
    result, result_count = _timer_result(text, "M14", 1)
    result["irq_count"] = result_count
    if result["irq_ok"]:
        result["result"] = "XNU handled one virtual timer IRQ, CPU 7 off and pages released"
    result["scope"] = ("One-shot timer diagnostic. IRQ count 2 means at least two. "
                       "Does not establish scheduling or iOS startup.")
    return result


def parse_m15(text):
    result, pulse_count = _timer_result(text, "M15", 5)
    result["pulse_count"] = pulse_count
    if result["irq_ok"]:
        result["result"] = "CPU 0 verified five consecutive XNU timer pulses, CPU 7 off and pages released"
    result["scope"] = ("Count covers only consecutive pulses verified by CPU 0. "
                       "Does not establish scheduling or iOS startup.")
    return result


def _worker_result(text, profile, target, grammar):
    lines = [line.strip() for line in text.splitlines() if "umi26-report:" in line]
    pattern = rf"(?:\(bootloader\)\s*)?umi26-report:\s*{profile}-{grammar}"
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError(f"missing, ambiguous or invalid {profile} response")
    status, stage, count = map(int, match.groups()[:3])
    if (count > target or (count and stage != 6) or (status == 0 and count != target) or
            (status == 22 and stage != 4) or (status == 24 and stage < 4) or
            (status in (26, 27, 28) and stage != 6) or (status in (26, 28) and count == target)):
        raise ValueError(f"inconsistent {profile} status, stage or count")
    result = _xnu_result(profile, status, stage)
    if profile in ("M17", "M18"):
        tail = match.group(4)
        if (status == 0) != bool(tail):
            raise ValueError(f"unexpected or missing {profile} timing")
        if tail:
            elapsed, monitored, irq, switches, late = (int(x, 16) for x in tail[1:].split("-"))
            hz = 19200000
            if profile == "M18":
                # Elapsed times are truncated to ms. Peak lateness retains tick precision.
                # The first worker must run before the second deadline. The second
                # must finish before 2 s and cannot exceed the run's total slack.
                valid = (300000 <= elapsed < 325000 and elapsed <= monitored < 330000
                         and late < min(3 * hz // 2, max(hz // 4, (elapsed - 299999) * 19200)))
                result.update(duration_ms=elapsed, monitored_ms=monitored)
            else:
                valid = (60 * hz <= elapsed < 85 * hz and elapsed <= monitored < 90 * hz
                         and late <= elapsed - 60 * hz)
                result.update(duration_ticks=elapsed, monitored_ticks=monitored)
            if not valid or irq < count or switches < count or late >= 2 * hz:
                raise ValueError(f"invalid {profile} timing or scheduler totals")
            result.update(timer_irqs=irq, boot_switches=switches, max_late_ticks=late)
    if profile == "M18":
        result["round_count"] = count
        result["worker_count"] = 2 * count if status == 0 else None
    else:
        result["worker_count"] = count
    result["wakeup_ok"] = status == 0
    return result


def parse_m16(text):
    result = _worker_result(text, "M16", 1, r"(0[0-8]|1[0-9]|2[0246])-([0-6])-([01])")
    if result["wakeup_ok"]:
        result["result"] = "XNU delayed worker woke the boot thread once, CPU 7 off and pages released"
    result["scope"] = ("One scheduled wakeup only. Does not establish scheduler stability, "
                       "trust service readiness or iOS startup.")
    return result


REPEATED_WORKER = r"(0[0-8]|1[0-9]|2[024678])-([0-6])-([0-9]{3})((?:-[0-9A-F]{8}){5})?"


def parse_m17(text):
    result = _worker_result(text, "M17", 600, REPEATED_WORKER)
    if result["wakeup_ok"]:
        result["result"] = "XNU completed 600 scheduled wakeups, CPU 7 off and pages released"
    result["scope"] = ("Bounded scheduler trial only. A full count requires status 00 for success. "
                       "Does not establish long-term stability or iOS startup.")
    return result


def parse_m18(text):
    result = _worker_result(text, "M18", 600, REPEATED_WORKER)
    if result["wakeup_ok"]:
        result["result"] = "XNU completed 600 rounds with two worker priorities, CPU 7 off and pages released"
    result["scope"] = ("Two workers per verified round. Total worker executions are inferred only on success. "
                       "Does not establish long-term stability or iOS startup.")
    return result


def _xnu_result(profile, status, stage):
    final_stage = {"M14": 5, "M15": 5, "M16": 6, "M17": 6, "M18": 6}.get(profile, 4)
    if ((status == 0 and stage != final_stage) or
            (stage and status in (1, 2, 3, 4, 5, 8, 10, 11, 12, 13, 19, 20))):
        raise ValueError(f"inconsistent {profile} status and XNU stage")
    reasons = ("wrong platform", "core busy", "non-identity mapping", "CPU_ON rejected",
               "XNU progress timeout", "invalid XNU progress or exit", "shutdown timeout",
               "affinity query failed", "memory readback failed", "invalid input or layout",
               "kernel entropy unavailable", "incomplete GIC or timer observation",
               "timer prerequisites or setup failed", "unexpected timer IRQ outcome",
               "interrupt or timer state restoration failed", "pulse record or handshake failed",
               "scheduling or timed worker wakeup failed", "worker records inconsistent",
               "scheduler trial timed out")
    result = (f"XNU reached stage {stage}, CPU 7 off and pages released" if status == 0 else
              MEMORY_STATUS[status] if status < 9 else reasons[status - 10])
    return {"diagnostic": profile, "status": status, "stage": stage, "xnu_ok": status == 0,
            "result": result, "scope": "Early XNU progress only. Does not establish iOS startup."}


def _profile(memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16, m17=False, m18=False):
    if sum((memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16, m17, m18)) > 1:
        raise ValueError("select one menu")
    if m18:
        return "M18", M18, parse_m18
    if m17:
        return "M17", M17, parse_m17
    if m16:
        return "M16", M16, parse_m16
    if m15:
        return "M15", M15, parse_m15
    if m14:
        return "M14", M14, parse_m14
    if m13:
        return "M13", M13, parse_m13
    if m12:
        return "M12", M12, parse_m12
    if handoff:
        return "M11", HANDOFF, parse_handoff
    if mmu:
        return "M10", MMU, parse_mmu
    if heartbeat:
        return "M9", HEARTBEAT, parse_heartbeat
    if exchange:
        return "M8", EXCHANGE, parse_exchange
    if memory:
        return "M7", MEMORY, parse_memory
    return "U6", COMMAND, parse_report


def _usb_timeout(timeout, m17, m18):
    if timeout is None:
        return 450 if m18 else 240 if m17 else 150
    maximum = 480 if m18 else 300
    if not 1 <= timeout <= maximum:
        raise ValueError(f"timeout must be 1 to {maximum} seconds")
    return timeout


def collect(fastboot, timeout=None, memory=False, exchange=False, heartbeat=False, mmu=False,
            handoff=False, m12=False, m13=False, m14=False, m15=False, m16=False, m17=False, m18=False):
    timeout = _usb_timeout(timeout, m17, m18)
    end = time.monotonic() + timeout
    _, command, decoder = _profile(memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16, m17, m18)
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Report unavailable. No phone action taken.")
        try:
            run = subprocess.run([fastboot, *command], capture_output=True,
                                 encoding="utf-8", errors="replace", timeout=remaining)
        except subprocess.TimeoutExpired:
            raise TimeoutError("Report unavailable. No phone action taken.") from None
        if run.returncode == 0:
            return decoder(run.stdout + "\n" + run.stderr)
        time.sleep(min(0.5, max(0, end - time.monotonic())))


def android_session(adb):
    """Return a transient identity only for a fully booted USB umi. Never log it."""
    def read(*args):
        try:
            run = subprocess.run([adb, "-d", *args], capture_output=True, timeout=3,
                                 encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            return ""
        return run.stdout.strip() if run.returncode == 0 else ""

    if read("get-state") != "device" or read("shell", "getprop", "ro.product.device") != "umi":
        return None
    serial = read("get-serialno")
    if not serial or serial == "unknown" or read("shell", "getprop", "sys.boot_completed") != "1":
        return None
    boot = read("shell", "cat", "/proc/sys/kernel/random/boot_id").lower()
    if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", boot):
        return None
    if serial == read("get-serialno"):
        return serial, boot
    return None


def observe_return(adb, before, timeout=210):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        now = android_session(adb)
        if now and now[0] == before[0] and now[1] != before[1]:
            return True
        time.sleep(2)
    return False


def watch(adb, fastboot, timeout=None, memory=False, exchange=False, heartbeat=False, mmu=False,
          handoff=False, m12=False, m13=False, m14=False, m15=False, m16=False, m17=False, m18=False):
    modes = (memory, exchange, heartbeat, mmu, handoff, m12, m13, m14, m15, m16, m17, m18)
    profile, _, _ = _profile(*modes)
    timeout = _usb_timeout(timeout, m17, m18)
    before = android_session(adb)
    if before is None:
        raise ValueError("start observation with one authorized, fully booted USB umi")
    print(f"Ready for {profile}. Receiver will not initiate a reboot.", flush=True)
    try:
        result = collect(fastboot, timeout, *modes)
    except (TimeoutError, ValueError):
        result = {"diagnostic": profile, "status": None}
    print("Waiting for Android. Report status:", result["status"], flush=True)
    result["android_return_confirmed"] = observe_return(adb, before)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fastboot", default="fastboot", help="trusted platform-tools fastboot")
    parser.add_argument("--timeout", type=int, help="seconds to wait for USB (450 for M18, 240 for M17, otherwise 150)")
    parser.add_argument("--watch-android", metavar="ADB", help="observe the same umi before and after the menu")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--memory-test", action="store_true", help="only query the M7 reservation menu")
    mode.add_argument("--exchange", action="store_true", help="only query the M8 exchange menu")
    mode.add_argument("--mmu-test", action="store_true", help="M10 CPU 7 with 16 KiB translation")
    mode.add_argument("--handoff", action="store_true", help="only query the M11 high VA handoff menu")
    mode.add_argument("--m12", action="store_true", help="only query the M12 early XNU diagnostic")
    mode.add_argument("--m13", action="store_true", help="only query the M13 read-only GIC and timer diagnostic")
    mode.add_argument("--m14", action="store_true", help="only query the M14 single timer IRQ diagnostic")
    mode.add_argument("--m15", action="store_true", help="only query the M15 timer pulse diagnostic")
    mode.add_argument("--m16", action="store_true", help="only query the M16 timed worker diagnostic")
    mode.add_argument("--m17", action="store_true", help="only query the M17 repeated wakeup diagnostic")
    mode.add_argument("--m18", action="store_true", help="only query the M18 two-worker diagnostic")
    mode.add_argument("--heartbeat", action="store_true", help="only query the M9 RAM program menu")
    parser.add_argument("--save", action="store_true", help="save only decoded fields under local/")
    args = parser.parse_args()
    modes = (args.memory_test, args.exchange, args.heartbeat, args.mmu_test, args.handoff,
             args.m12, args.m13, args.m14, args.m15, args.m16, args.m17, args.m18)
    try:
        args.timeout = _usb_timeout(args.timeout, args.m17, args.m18)
        if args.watch_android:
            result = watch(args.watch_android, args.fastboot, args.timeout, *modes)
        else:
            result = collect(args.fastboot, args.timeout, *modes)
        rendered = json.dumps(result, indent=2)
        print(rendered)
        if args.save:
            folder = Path(__file__).resolve().parents[1] / "local"
            folder.mkdir(exist_ok=True)
            with (folder / f"{result['diagnostic'].lower()}-{time.time_ns()}.json").open("x", encoding="utf-8") as stream:
                stream.write(rendered + "\n")
        if (result["status"] is None or result.get("android_return_confirmed") is False or
                result.get("reservation_ok") is False or result.get("exchange_ok") is False or
                result.get("heartbeat_ok") is False or result.get("xnu_ok") is False):
            raise SystemExit(3)
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
