"""Inspect a single USB-connected Mi 10 through authorized, ordinary ADB shell reads.

Only static device properties, display size and named block links are requested.
Does not request root, reboot, pull files, or write device storage.
"""
import argparse
import json
import re
import subprocess

# Device-specific assumptions in EndermanV/hackios-xnu-kernel-umi @ eeb043a.
# These are comparison values, not a destination for any operation.
REFERENCE_BUILD = "V14.0.4.0.TJBCNXM"
REFERENCE_DARWIN = "/dev/block/sda34"
PROPERTIES = ("ro.product.device", "ro.soc.model", "ro.build.version.release",
              "ro.build.version.incremental", "ro.boot.slot_suffix", "ro.boot.vbmeta.device_state")
PARTITIONS = ("boot", "boot_a", "boot_b", "recovery", "super", "userdata", "darwin")


def evaluate(props, links):
    notes = []
    if props.get("ro.product.device") != "umi":
        return ["unexpected_or_unknown_device"]
    if props.get("ro.build.version.incremental") != REFERENCE_BUILD:
        notes.append("android_build_differs_from_reference_or_unknown")
    if not links.get("boot") or not links.get("recovery"):
        notes.append("missing_boot_or_recovery_link")
    if links.get("boot_a") or links.get("boot_b") or props.get("ro.boot.slot_suffix"):
        notes.append("review_slot_layout")
    if not links.get("userdata"):
        notes.append("userdata_link_unknown")
    elif links["userdata"] == REFERENCE_DARWIN:
        notes.append("reference_darwin_node_is_android_userdata")
    if not links.get("darwin"):
        notes.append("darwin_link_not_visible")
    elif links["darwin"] != REFERENCE_DARWIN:
        notes.append("darwin_link_differs_from_reference")
    if links.get("darwin") and any(links["darwin"] == links.get(key)
                                   for key in PARTITIONS if key != "darwin"):
        notes.append("darwin_aliases_android_partition")
    return notes


def collect(read):
    props = {PROPERTIES[0]: read("getprop", PROPERTIES[0])}
    if props[PROPERTIES[0]] != "umi":
        raise ValueError("Expected one authorized Xiaomi Mi 10 (umi) over USB")
    for name in PROPERTIES[1:]:
        props[name] = read("getprop", name)
    links = {}
    for name in PARTITIONS:
        target = read("readlink", "/dev/block/by-name/" + name, missing_ok=True)
        links[name] = target if re.fullmatch(r"/dev/block/[a-zA-Z0-9_.-]+", target) else None
    physical = re.search(r"Physical size:\s*(\d+x\d+)", read("wm", "size", missing_ok=True))
    return {"properties": props, "partition_links": links,
            "display_pixels": physical[1] if physical else None,
            "reference_conflicts": evaluate(props, links),
            "scope": "inventory only; neither image identity nor partition sizes were verified"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb", help="path to a trusted adb executable")
    args = parser.parse_args()

    def read(*params, missing_ok=False):
        run = subprocess.run([args.adb, "-d", "shell", *params], capture_output=True,
                             encoding="utf-8", errors="replace", timeout=15)
        if run.returncode != 0:
            if missing_ok and run.returncode == 1 and not run.stderr.strip():
                return ""
            raise ValueError("ADB read failed. Check USB authorization and connect only one device.")
        return run.stdout.strip()

    try:
        result = collect(read)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
