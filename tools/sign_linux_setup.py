#!/usr/bin/env python3
"""Create and verify detached OpenSSL signatures for XNU's Linux SETUP tools only."""
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile

TOOLS = ("config", "decomment", "installfile", "kextsymboltool", "replacecontents", "setsegname")


def tool_path(root, name):
    root = Path(root).resolve(strict=True)
    if name not in TOOLS or platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("expected a Linux x86-64 XNU SETUP tool")
    path = root / "SETUP" / name / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("expected a regular file inside OBJROOT/SETUP")
    with path.open("rb") as stream:
        head = stream.read(64)
    if (len(head) != 64 or head[:7] != b"\x7fELF\x02\x01\x01" or
            struct.unpack_from("<HH", head, 16) not in {(2, 62), (3, 62)}):
        raise ValueError("not an x86-64 Linux host executable")
    return path


def openssl(*args):
    subprocess.run(["/usr/bin/openssl", *args], check=True)


def verify(path, public, signature):
    openssl("dgst", "-sha256", "-verify", public, "-signature", signature, path)


def sign(path, private, public):
    output = path.with_suffix(".sig")
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".linux-sign-") as d:
        sig = Path(d) / "tool.sig"
        openssl("dgst", "-sha256", "-sign", private, "-out", sig, path)
        verify(path, public, sig)
        sig.replace(output)


def main(args):
    root = Path(os.environ["OBJROOT"])
    public = Path(os.environ["UMI_HOST_PUBLIC"])
    if args == ["--verify-all"]:
        for name in TOOLS:
            path = tool_path(root, name)
            verify(path, public, path.with_suffix(".sig"))
        return
    if len(args) != 3 or args[:2] != ["-s", "-"]:
        raise ValueError("unsupported host signing request")
    path = tool_path(root, args[2])
    if Path.cwd() != path.parent:
        raise ValueError("wrong host tool directory")
    sign(path, Path(os.environ["UMI_HOST_PRIVATE"]), public)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Linux SETUP signing failed: {exc}")
