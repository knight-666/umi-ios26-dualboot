"""Exercise the UMI loader's chosen node against Darwin's built-in board lookup."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if __package__:
    from .build_loader import ROOT, stage, isolate, between
else:
    from build_loader import ROOT, stage, isolate, between


BOARD_FILES = {
    "arch/arm64/boot/src/platform.h": "22f1f98148ef29603a83f639f217d9e039cd0443ccfee170faa1e8609a4f9e9b",
    "tools/boards.py": "051ff3535d9ae343adffef8a2d71f93d4cb72842ffa6a39a2ac62a857aa38ca6",
    "tools/boarddata.py": "094f05e1d5fbe41aab63013487fa14d4e9f3af5f5ad3f39df7d635d752a4caa0",
    "tools/boardfile.py": "ac9a317c1d57c4f3f353c5c07b970c9dfc0aee084c6ed1b23dcb4230b98c5841",
    "tools/devicetree.py": "61ccb463588639a95b54e2d4870c5a84bffd37ce7b8c40667e551d53887f1e10",
    "drivers/board/board.h": "d3e810367cef12bb3e9a58bd4f30a136e8eccfc5646378c57e706298ebaea274",
    "drivers/board/board.c": "8e583d343706afdf73cbe0bb6e2229ff7d8151314e7ec45cf0e4901c5ae5576c",
}


COMMON_FILES = {
    "arch/arm64/boot/src/platform.h": "5c24d7fe9f95fc5a0603e236afe61a9b332b20bbe4d2911828ab8435e4a8d5e4",
    "tools/boards.py": "260e8f568b857e347af640cae78bc5868783e7b111d8620a9a8d302455ea4ddb",
    "tools/boardfile.py": BOARD_FILES["tools/boardfile.py"],
    "tools/devicetree.py": "521dc6fc48f740cd08f5a00884dba1f57bf38b1e27ad17430d00ba952ca1c515",
    "drivers/board/board.h": "808182ea92af6033b2435b933b30ff70d325cc319808593db6204d3c114190c5",
    "drivers/board/board.c": "63a38cd432abaabf75dad11929400561aa85ac809550206a5d77ee001411db42",
}


def prepare(umi, darwin, tmp):
    stage(umi, darwin, tmp)
    isolate(tmp)
    loader = (tmp / "loader.c").read_text(encoding="utf-8")
    platform = between(loader, "struct platform {", "static const struct platform platform_qemu_virt")
    platform += between(loader, "static const struct platform platform_umi =", "\n};") + "\n};\n"
    (tmp / "umi_platform.inc").write_text(platform, encoding="utf-8")
    header = "drivers/board/board.h"
    digest = hashlib.sha256((darwin / header).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    common = digest == COMMON_FILES[header]
    for name, expected in (COMMON_FILES if common else BOARD_FILES).items():
        data = (darwin / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"unexpected board source revision: {name}")
        dest = tmp / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    board = (tmp / "drivers/board/board.c").read_text(encoding="utf-8")
    prefix = "hakios" if common else "darwin"
    reader = between(board, f"static const struct {prefix}_board *found;", f"unsigned\n{prefix}_board_cpu_groups(")
    (tmp / "lookup.inc").write_text(reader, encoding="utf-8")
    # Include only this project's device, never a developer's global device list.
    env = dict(os.environ, DARWIN_DEVICES="", HAKIOS_DEVICES="", PYTHONPATH="")
    gen = [sys.executable, "tools/boards.py", "--devices", str(ROOT / "devices")]
    subprocess.run(gen + ["check"], env=env, cwd=tmp, check=True)
    subprocess.run(gen + ["gen", "--out", str(tmp)], env=env, cwd=tmp, check=True)
    return common


def check(umi, darwin, tmp, expected_common=False):
    if prepare(umi, darwin, tmp) != expected_common:
        raise ValueError("board source does not match selected branch")
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-I", str(tmp), str(ROOT / "tests/umi26_board.c"), "-o", "board-test"],
                   cwd=tmp, check=True)
    subprocess.run([str(tmp / "board-test")], cwd=tmp, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--umi", type=Path, required=True)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--darwin", type=Path)
    sources.add_argument("--common", type=Path)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="umi26-board-") as work:
            check(args.umi, args.darwin or args.common, Path(work).resolve(), bool(args.common))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
