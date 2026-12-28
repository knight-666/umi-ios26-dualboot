"""Extract only numeric, direct SM8250 stream declarations for local CPU tests."""
import argparse
from collections import Counter
from pathlib import Path
import struct
import tempfile

if __package__:
    from .check_umi_boot import check_tree, trees
else:
    from check_umi_boot import check_tree, trees


CONTROLLERS = {
    "/soc/apps-smmu@15000000": (1, (0x15000000, 0x100000, 0x15182000, 0x20)),
    "/soc/kgsl-smmu@3da0000": (2, (0x03da0000, 0x10000, 0x03dc2000, 0x20)),
}
DISPLAY = "/soc/qcom,mdss_mdp@ae00000/qcom,smmu_sde_"
GPU = "/soc/qcom,kgsl-iommu@3da0000/gfx3d_"
SAMPLES = {"/soc/ssusb@a600000": 1, DISPLAY + "unsec_cb": 1, DISPLAY + "sec_cb": 1,
           GPU + "user": 2, GPU + "secure": 2}
UFS = "/soc/ufshc@1d84000"


def normalize(clients, providers):
    """Give each node a deterministic local number. Preserve same-node aliases."""
    rows = []
    for client, (path, cells) in enumerate(sorted(clients.items()), 1):
        if not cells or len(cells) % 3:
            raise ValueError("truncated iommus property")
        for k in range(0, len(cells), 3):
            handle, sid, mask = cells[k:k+3]
            controller = providers.get(handle)
            if controller not in (1, 2) or not (0 <= sid <= 65535 and 0 <= mask <= 65535):
                raise ValueError("unknown provider or unsupported stream width")
            if controller != SAMPLES.get(path, controller):
                raise ValueError("unexpected UMI client/controller pairing")
            rows.append((controller, client, sid, mask))
            if len(rows) > 256:
                raise ValueError("too many rows for the diagnostic")
    if not rows:
        raise ValueError("no direct declarations")
    return tuple(sorted(rows))


def inspect(data):
    import libfdt
    dt = libfdt.Fdt(data)

    def prop(node, key):
        value = dt.getprop(node, key, quiet=(libfdt.NOTFOUND,))
        return None if isinstance(value, int) else value

    def cells(node, name):
        return tuple(dt.getprop(node, name).as_uint32_list())

    soc = dt.path_offset("/soc")
    if (cells(soc, "#address-cells") != (1,) or cells(soc, "#size-cells") != (1,)
            or cells(soc, "ranges") != (0, 0, 0, 0xffffffff)):
        raise ValueError("unexpected SoC bus layout")
    providers = {}
    for path, (key, regs) in CONTROLLERS.items():
        node = dt.path_offset(path)
        handle = dt.get_phandle(node)
        if (handle in (0, 0xffffffff) or handle in providers or
                dt.node_offset_by_phandle(handle) != node or
                "qcom,qsmmu-v500" not in dt.getprop(node, "compatible").as_stringlist() or
                cells(node, "#iommu-cells") != (2,) or cells(node, "reg") != regs or
                prop(node, "status") not in (None, b"okay\0", b"ok\0")):
            raise ValueError("unsupported SMMU provider")
        providers[handle] = key

    clients, indirect = {}, {}
    node, depth = -1, 0
    while True:
        node, depth = dt.next_node(node, depth, quiet=(libfdt.NOTFOUND,))
        if node < 0 or depth < 0:
            break
        direct = prop(node, "iommus")
        if direct is not None:
            clients[dt.get_path(node)] = tuple(direct.as_uint32_list())
        mapping = prop(node, "iommu-map")
        if mapping is not None:
            indirect[dt.get_path(node)] = bytes(mapping)
    if not SAMPLES.keys() <= clients.keys():
        raise ValueError("missing UMI client declaration")
    ufs = dt.path_offset(UFS)
    if dt.getprop(ufs, "compatible").as_str() != "qcom,ufshc":
        raise ValueError("unexpected UFS controller")
    disabled = prop(ufs, "status") == b"disabled\0"
    rows = normalize(clients, providers)
    print(f"{len(clients)} direct nodes, {len(rows)} rows {dict(Counter(r[0] for r in rows))}, "
          f"{len(indirect)} indirect maps excluded; UFS disabled={disabled}, direct={UFS in clients}")
    return rows, tuple(sorted(clients)), indirect, disabled


def compare(inputs):
    baseline = None
    with tempfile.TemporaryDirectory(prefix="umi-dma-") as folder:
        path = Path(folder, "ref.dtb")
        for data in inputs:
            if not 40 <= len(data) <= 16 * 1024 * 1024:
                raise ValueError("invalid reference size")
            path.write_bytes(data)
            if not check_tree(path):
                continue
            result = inspect(data)
            if baseline is not None and baseline != result:
                raise ValueError("reference trees disagree, review separately")
            baseline = result
    if baseline is None:
        raise ValueError("no Kona hardware descriptions")
    return baseline[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--boot", type=Path)
    source.add_argument("--dtb", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, help="optional new local numeric test input")
    args = parser.parse_args()
    if args.boot:
        with args.boot.open("rb") as stream:
            rows = compare(trees(stream))
    else:
        rows = compare(p.read_bytes() for p in args.dtb)
    if args.output:
        with args.output.open("xb") as f:
            for row in rows:
                f.write(struct.pack("<4I", *row))
    print("Declarations include inactive and test clients. No live routing inferred.")


if __name__ == "__main__":
    main()
