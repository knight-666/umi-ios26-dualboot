"""Synthetic, single-CPU UMI-shaped device tree for the offline QEMU probe."""
import os
import struct
import zlib


def empty_bank():
    """An empty CHRP options bank in guest RAM. No device variables."""
    buf = bytearray(8192)
    for offset, tag, name, length in ((0, 0x5a, b"nvram", 32), (32, 0x70, b"common", len(buf) - 32)):
        struct.pack_into("<BxH12s", buf, offset, tag, length // 16, name)
        buf[offset + 1] = (sum(buf[offset:offset + 16]) - 1) % 255 + 1
    struct.pack_into("<I", buf, 20, 1)
    struct.pack_into("<I", buf, 16, zlib.adler32(buf[20:]))
    return bytes(buf)


def node(name, values, *children):
    buf = bytearray(struct.pack("<II", len(values) + 1, len(children)))
    for key, value in [("name", name), *values.items()]:
        if isinstance(value, str):
            value = value.encode() + b"\0"
        elif isinstance(value, int):
            value = struct.pack("<I", value)
        elif isinstance(value, tuple):
            value = struct.pack("<" + "Q" * len(value), *value)
        if len(key.encode()) >= 32:
            raise ValueError("property name too long")
        buf += struct.pack("<32sI", key.encode(), len(value)) + value
        buf += bytes(-len(value) % 4)
    return bytes(buf) + b"".join(children)


def guest_tree(base, size, virt=False, paired=False, *, lab_module=None, tree_pa=None):
    if virt and paired:
        raise ValueError("incompatible QEMU modes")
    # GIC offsets relative to the I/O window. No phone identifiers.
    dist, rd = (0x07f00000, 0x07fa0000) if virt or paired else (0x17900000, 0x17960000)
    affinity = 7 if paired else (0 if virt else 0x700)
    cells = {"#address-cells": 2, "#size-cells": 2}
    # Private loopback in the ADT itself, never the system TrustCache property.
    mapping = {}
    if lab_module is not None:
        if not virt or not tree_pa or tree_pa % 4 or len(lab_module) != 48:
            raise ValueError("expected a fixed QEMU lab module and aligned tree")
        bundle = struct.pack("<II", 1, 8) + lab_module
        mapping = {"UMI-Lab-Range": (0, len(bundle)), "UMI-Lab-Bytes": bundle}
    chosen = node("chosen", {"dram-base": (base,), "dram-size": (size + 0x100000,),
                             "nvram-proxy-data": empty_bank(), "nvram-bank-size": 8192,
                             "nvram-bank-count": 1, "nvram-current-bank": 0,
                             "random-seed": os.urandom(256), "psci-method": "hvc" if paired else "smc",
                             "darwin-board": "umi", "hakios-board": "umi"},
                  node("memory-map", mapping))
    cpu = node("cpu0", {"device_type": "cpu", "state": "running", "reg": affinity, "cpu-id": 0,
                        "timebase-frequency": (19200000,), "fixed-frequency": (19200000,),
                        "clock-frequency": (1800000000,), "bus-frequency": (100000000,),
                        "memory-frequency": (100000000,), "peripheral-frequency": (24000000,)})
    gic = node("gic", {"device_type": "interrupt-controller", "compatible": "arm,gic-v3",
                       "reg": (dist, 0x10000, rd, 0x100000)})
    bus = node("arm-io", {**cells, "device_type": "umi", "ranges": (0, 0x100000, 0x3ff00000)}, gic)
    tree = node("device-tree", {**cells, "platform-name": "umi"}, chosen,
                node("cpus", {}, cpu), bus, node("defaults", {}), node("options", {}))
    if mapping:
        def locate(key, value):
            field = struct.pack("<32sI", key, len(value)) + value
            if tree.count(field) != 1:
                raise ValueError("ambiguous lab property")
            return tree.index(field) + 36

        slot = locate(b"UMI-Lab-Range", struct.pack("<QQ", 0, len(bundle)))
        offset = locate(b"UMI-Lab-Bytes", bundle)
        tree = tree[:slot] + struct.pack("<Q", tree_pa + offset) + tree[slot+8:]
    return tree
