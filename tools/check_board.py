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


def prepare(umi, darwin, tmp):
    stage(umi, darwin, tmp)
    isolate(tmp)
    loader = (tmp / "loader.c").read_text(encoding="utf-8")
    platform = between(loader, "struct platform {", "static const struct platform platform_qemu_virt")
    platform += between(loader, "static const struct platform platform_umi =", "\n};") + "\n};\n"
    (tmp / "umi_platform.inc").write_text(platform, encoding="utf-8")
    for name, expected in BOARD_FILES.items():
        data = (darwin / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"unexpected board source revision: {name}")
        dest = tmp / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    board = (tmp / "drivers/board/board.c").read_text(encoding="utf-8")
    reader = between(board, "static const struct darwin_board *found;", "unsigned\ndarwin_board_cpu_groups(")
    (tmp / "lookup.inc").write_text(reader, encoding="utf-8")
    # Include only this project's device, never a developer's global device list.
    env = dict(os.environ, DARWIN_DEVICES="", PYTHONPATH="")
    gen = [sys.executable, "tools/boards.py", "--devices", str(ROOT / "devices")]
    subprocess.run(gen + ["check"], env=env, cwd=tmp, check=True)
    subprocess.run(gen + ["gen", "--out", str(tmp)], env=env, cwd=tmp, check=True)


def check(umi, darwin, tmp):
    prepare(umi, darwin, tmp)
    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-I", str(tmp), str(ROOT / "tests/umi26_board.c"), "-o", "board-test"],
                   cwd=tmp, check=True)
    subprocess.run([str(tmp / "board-test")], cwd=tmp, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--umi", type=Path, required=True)
    parser.add_argument("--darwin", type=Path, required=True)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="umi26-board-") as work:
            check(args.umi, args.darwin, Path(work).resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
