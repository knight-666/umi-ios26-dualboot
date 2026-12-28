"""Synthetic, single-CPU UMI-shaped device tree for the offline QEMU probe."""
import os
import struct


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


def guest_tree(base, size):
    # Single logical CPU, physical affinity 0x700. No phone identifiers.
    cells = {"#address-cells": 2, "#size-cells": 2}
    chosen = node("chosen", {"dram-base": (base,), "dram-size": (size + 0x100000,),
                             "random-seed": os.urandom(256), "psci-method": "smc",
                             "darwin-board": "umi", "hakios-board": "umi"},
                  node("memory-map", {}))
    cpu = node("cpu0", {"device_type": "cpu", "state": "running", "reg": 0x700, "cpu-id": 0,
                        "timebase-frequency": (19200000,), "fixed-frequency": (19200000,),
                        "clock-frequency": (1800000000,), "bus-frequency": (100000000,),
                        "memory-frequency": (100000000,), "peripheral-frequency": (24000000,)})
    gic = node("gic", {"device_type": "interrupt-controller", "compatible": "arm,gic-v3",
                       "reg": (0x17900000, 0x10000, 0x17960000, 0x100000)})
    bus = node("arm-io", {**cells, "device_type": "umi", "ranges": (0, 0x100000, 0x3ff00000)}, gic)
    return node("device-tree", {**cells, "platform-name": "umi"}, chosen,
                node("cpus", {}, cpu), bus, node("defaults", {}), node("options", {}))
