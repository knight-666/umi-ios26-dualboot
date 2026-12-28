"""Build the unmodified common provider for local, diskless XNU diagnostics."""
import hashlib
from pathlib import Path
import shutil
import tempfile

if __package__:
    from .build_xnu_probe import compile_component
else:
    from build_xnu_probe import compile_component


# HakiOS common af2c28996adea7dabcc63fe323a8170e1e8b9dd3, crypto/.
# These are source file checksums, never keys or generator state.
FILES = {
    "mc_aes.c": "001b86d93723315ce163be6e830ce88f7fedcb9e4ef554df2ce509b866744fa2",
    "mc_chacha.c": "3429192e87671069ea7d04cf364469b980348eed09998d68eb2e21a91d4e86c6",
    "mc_digests.c": "64b30e9c4378eb8ebc910647fdf2c22854d51266f1c7ae4dc75da0fd3f2f6219",
    "mc_provider.c": "5aa3d39b479026c22cee9b084e5c9103d28705f4733b15c06b3ceda168915c5d",
    "minicrypto.h": "abb19a5c731b1d022ab1b7b38079f71ed44472c83bd4e7d6b12d79b2503fe097",
}


def stage(directory, dest):
    dest.mkdir()
    for name, digest in FILES.items():
        data = (directory / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"unrecognized HakiOS common source: {name}")
        (dest / name).write_bytes(data)


def build_provider(directory, tree, output):
    with tempfile.TemporaryDirectory(prefix="umi-rng-") as work:
        tmp = Path(work).resolve()
        inc = tmp / "crypto"
        stage(directory, inc)
        # Use the same OSFMK private headers and UMI macros as the IRQ driver.
        objects = []
        for src in sorted(inc.glob("*.c")):
            compile_component(tmp, src, tree, inc, "machine_routines")
            objects.append(tmp / (src.stem + ".o"))
        output.mkdir()
        return [Path(shutil.copyfile(obj, output / obj.name)) for obj in objects]
