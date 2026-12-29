"""Inspect a single USB-connected Mi 10 through authorized, ordinary ADB shell reads.

Only selected properties, display size, CPU feature lists and named device links are requested.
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

# These are fixed Linux platform device names, never supplied by the caller.
DMA_DEVICES = {
    "apps": ("15000000.apps-smmu", "arm-smmu"),
    "gpu": ("3da0000.kgsl-smmu", "arm-smmu"),
    "ufs": ("1d84000.ufshc", "ufshcd-qcom"),
    "usb": ("a600000.ssusb", "msm-dwc3"),
    "display": ("ae00000.qcom,mdss_mdp:qcom,smmu_sde_unsec_cb", "msmdrm_smmu"),
    "display_secure": ("ae00000.qcom,mdss_mdp:qcom,smmu_sde_sec_cb", "msmdrm_smmu"),
    "gpu_user": ("3da0000.qcom,kgsl-iommu:gfx3d_user", None),
    "gpu_secure": ("3da0000.qcom,kgsl-iommu:gfx3d_secure", None),
}


def collect_features(read):
    """Android may expose only the common subset across CPUs, or omit PAC entirely."""
    if read("getprop", "ro.product.device") != "umi":
        raise ValueError("expected an authorized Xiaomi Mi 10 (umi)")
    # Filter on the device. Never read the Serial or Hardware lines.
    lines = read("grep", "-E", "'^(processor|Features)[[:space:]]*:'", "/proc/cpuinfo")
    cpus = {}
    current = None
    for line in lines.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "processor" and re.fullmatch("[0-7]", value.strip()):
            current = int(value)
            if current in cpus:
                raise ValueError("duplicate CPU report")
            cpus[current] = None
        elif key.strip() == "Features" and current is not None and cpus[current] is None:
            flags = value.split()
            cpus[current] = [name for name in ("paca", "pacg") if name in flags]
        else:
            raise ValueError("unexpected Android CPU report")
    return {"cpu_rows": len(cpus), "feature_rows": sum(v is not None for v in cpus.values()),
            "rows_reporting": {name: [i for i, v in cpus.items() if v and name in v]
                               for name in ("paca", "pacg")},
            "scope": "Android capability list only. Missing flags do not rule out hardware support."}


def collect_dma(read):
    if read("getprop", "ro.product.device") != "umi":
        raise ValueError("expected an authorized Xiaomi Mi 10 (umi)")
    drivers, groups = {}, {}
    for role, (name, expected) in DMA_DEVICES.items():
        base = "/sys/bus/platform/devices/" + name + "/"
        if expected:
            link = read("readlink", base + "driver", missing_ok=True)
            drivers[role] = link.endswith("/bus/platform/drivers/" + expected)
        if role not in ("apps", "gpu"):
            link = read("readlink", base + "iommu_group", missing_ok=True)
            match = re.search(r"/kernel/iommu_groups/([0-9]+)$", link)
            groups[role] = int(match[1]) if match else None
    # Group numbers are assigned at runtime. Report relationships only.
    selected = [groups[k] for k in ("usb", "display", "display_secure", "gpu_user", "gpu_secure")]
    return {"expected_driver_visible": drivers,
            "group_visible": {k: v is not None for k, v in groups.items()},
            "five_distinct_client_groups": None if None in selected else len(set(selected)) == 5,
            "scope": "Android only. Missing links are inconclusive. No DMA permissions inferred."}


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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dma", action="store_true", help="only inspect selected platform links")
    mode.add_argument("--features", action="store_true", help="only check Android PAC feature flags")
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
        inspect = collect_features if args.features else collect_dma if args.dma else collect
        result = inspect(read)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
