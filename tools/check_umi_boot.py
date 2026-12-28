"""Read the hardware declarations in a local Mi 10 Android v2 boot image."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile


def trees(stream):
    """Visit the concatenated Kona trees without unpacking Linux or user data."""
    head = stream.read(1660)
    if len(head) != 1660 or head[:8] != b"ANDROID!":
        raise ValueError("expected Android boot image")
    if struct.unpack_from("<II", head, 36) != (4096, 2):
        raise ValueError("expected 4096-byte pages and header version 2")
    start = 4096
    for pos in (8, 16, 24, 1632):
        length, = struct.unpack_from("<I", head, pos)
        start += (length + 4095) & ~4095
    size, = struct.unpack_from("<I", head, 1648)
    if not 40 <= size <= 16 * 1024 * 1024:
        raise ValueError("unexpected DTB region length")
    stream.seek(start)
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("incomplete DTB region")
    i = 0
    while i < size:
        if size-i < 40 or data[i:i+4] != b"\xd0\x0d\xfe\xed":
            raise ValueError("missing DTB header")
        length, = struct.unpack_from(">I", data, i+4)
        if not 40 <= length <= size-i:
            raise ValueError("invalid DTB length")
        yield data[i:i+length]
        i += length


def check_tree(path):
    def read(node, key, fmt="u"):
        output = subprocess.check_output(["fdtget", "-t", fmt, path, node, key], text=True)
        return output.strip() if fmt == "s" else tuple(map(int, output.split()))

    # The reference boot image also carries a small metadata-only tree.
    props = subprocess.check_output(["fdtget", "-p", path, "/"], text=True).split()
    if set(props) == {"qcom,rtic-id", "MP_DATA"}:
        if subprocess.check_output(["fdtget", "-l", path, "/"], text=True).strip():
            raise ValueError("unexpected child of metadata tree")
        return False
    if "qcom,kona" not in read("/", "compatible", "s").split():
        raise ValueError("not a Kona device tree")
    for core in range(8):
        reg = core << 8
        if read(f"/cpus/cpu@{reg:x}", "reg") != (0, reg):
            raise ValueError(f"unexpected MPIDR for CPU {core}")
    if read("/psci", "method", "s") != "smc":
        raise ValueError("expected PSCI via SMC")
    gcc = "/soc/qcom,gcc@100000"
    if ("qcom,gcc-kona" not in read(gcc, "compatible", "s").split() or
            read(gcc, "reg") != (0x00100000, 0x001f0000)):
        raise ValueError("unexpected UMI clock controller")
    gic = "/soc/interrupt-controller@17a00000"
    if ("arm,gic-v3" not in read(gic, "compatible", "s").split() or
            read(gic, "reg") != (0x17a00000, 0x10000, 0x17a60000, 0x100000)):
        raise ValueError("GICv3 mapping mismatch")
    if read("/soc/timer", "clock-frequency") != (19200000,):
        raise ValueError("unexpected timer rate")
    irq = read("/soc/timer", "interrupts")
    if irq[0::3] != (1, 1, 1, 1) or irq[1::3] != (13, 14, 11, 12) or len(irq) != 12:
        raise ValueError("unexpected timer interrupts")
    return True


def check_image(image):
    with tempfile.TemporaryDirectory(prefix="umi26-dt-") as tmp, image.open("rb") as stream:
        path = Path(tmp) / "tree.dtb"
        count = 0
        for data in trees(stream):
            path.write_bytes(data)
            count += int(check_tree(path))
        if not count:
            raise ValueError("no Kona hardware description")
        print(f"PASS: {count} DTBs, 8 MPIDRs, SMC, Kona GCC, GICv3, 19.2 MHz and timer PPIs")
        print("Hardware declarations only. Does not verify device identity or bootability.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    try:
        check_image(parser.parse_args().image)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
