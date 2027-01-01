"""Check staged content or reachable history without printing file contents."""
import argparse
import hashlib
from pathlib import PurePosixPath
import re
import subprocess
import sys

ROOT_FILES = {".gitignore", ".gitattributes", "README.md", "CONTRIBUTING.md", "NOTICE.md", "AGENTS.md"}
TEXT = {
    "tools": {".py", ".sh"},
    "tests": {".py", ".c", ".h"},
    "devices": {".dts", ".dtsi"},
    "docs": {".md"},
    "kernel": {".h", ".c", ".inc"},
    "loader": {".h", ".patch"},
    ".github": {".md", ".yml", ".yaml"},
    "LICENSES": {".txt"},
}
# Reviewed, pre-rendered menu captions. Review the source of any replacement.
CAPTION_HASHES = {
    "19b557269318cdd0487db95d3374fb28ad56f0e7d17c11e6ef44707c58929daf",  # Chinese menu 03
    "c6bac13352ebc20da2a9c84bb636402837d0f28bf422dda4a192f54fa2d11ddf",  # Chinese menu 04
}
# Only the two workflows already in history are advisory. Never allow these
# in the index, even if someone restores a byte-identical copy.
LEGACY_UPLOADS = {"a12726064fb251178ae7e6c7b8b6372bb4329754", "009cff0d6aebfa799de115bac49ca896a64cefcb"}
LIMIT = 256 * 1024
SENSITIVE = re.compile(
    r"-----BEGIN [^-\n]*PRIVATE KEY-----|"
    r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}|"
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
    r"https?://[^/\s:@]+:[^/\s@]+@|"
    r"(?i:\b(?:authorization:\s*bearer|token|secret|password|imei|serialno|udid)"
    r"[\s\"'=:]+[a-zA-Z0-9_./+-]{12,})|"
    r"(?i:(?:[a-z]:[\\/]+users[\\/]+|/mnt/[a-z]/users/|/(?:users|home)/)[\w.-]+/?)"
)
BULK = re.compile(r"(?:\\x[\da-fA-F]{2}){32,}|(?:0x[\da-fA-F]{2}\s*,\s*){32,}|[A-Za-z0-9+/]{512,}")
SPARSE_BYTES = re.compile(r"(?:\[\d+\]\s*=\s*\d{1,3},\s*){32,}")


def inspect(name, data, legacy_upload=False):
    path = PurePosixPath(name)
    lower = name.lower()
    if (name not in ROOT_FILES and
            (len(path.parts) < 2 or path.suffix not in TEXT.get(path.parts[0], set()))):
        return "unreviewed path or file type"
    if (path.name.lower() in {"identity.h", "owner_key.h", "darwin_identity.h", "umi26_apfs_fixture.h"}
            or lower.endswith(("_fw.h", ".iig.h")) or ".sdk/" in lower or ".framework/" in lower
            or "/driverkit/" in lower or "/export_hdrs/" in lower):
        return "generated interface, SDK or device material"
    if len(data) > LIMIT or b"\0" in data or data.startswith((b"XNUP", b"IDNT", b"ANDROID!", b"!<arch>")):
        return "oversize or binary payload"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "non-UTF-8 content"
    if text.startswith("version https://git-lfs.github.com/spec/"):
        return "LFS object requires separate review"
    if SENSITIVE.search(text):
        return "possible secret, identifier or local path"
    if name == "loader/umi26_labels.h":
        if hashlib.sha256(data).hexdigest() not in CAPTION_HASHES:
            return "changed caption data requires review"
    elif name == "loader/umi26_labels5.h":
        if hashlib.sha256(data).hexdigest() != "b361a04e23a29dabd9f114a3471c1a833059249d5a916ccc89ecaf662a6924cd":
            return "changed core diagnostic captions require review"
    elif name == "loader/umi26_labels6.h":
        if hashlib.sha256(data).hexdigest() != "48fc616519983c34755474669c04c51756a51d6268dc984d8cf1fe9804c503ab":
            return "changed feature diagnostic captions require review"
    elif BULK.search(text) or SPARSE_BYTES.search(text):
        return "possible embedded binary"
    if ("@APPLE_OSREFERENCE_" + "LICENSE_HEADER_START@" in text or
            (path.parts[0] in {"tools", "devices", "kernel", "loader", "tests"} and
             re.search(r"(?i)(?:copyright|©)[^\n]{0,80}\b"
                       r"(?:apple|qualcomm|xiaomi)\b", text)) or
            re.search(r"iig\(DriverKit-[^)]+\) generated from", text)):
        return "third-party source header requires review"
    if lower.startswith(".github/workflows/") and not legacy_upload:
        if re.search(r"(?i)upload-artifact|actions/cache@|gh\s+release\s+(?:create|upload)", text):
            return "workflow publication requires review"
    return None


def git(*args):
    return subprocess.check_output(["git", *args])


def records(rev):
    raw = git("ls-tree", "-rz", rev) if rev else git("ls-files", "--stage", "-z")
    for record in raw.split(b"\0"):
        if not record:
            continue
        header, filename = record.split(b"\t", 1)
        mode, second, third = header.decode().split()
        if not rev and third != "0":
            raise ValueError("resolve staged conflicts before checking")
        yield filename.decode("utf-8"), mode, third if rev else second


def read_blob(reader, oid):
    reader.stdin.write((oid + "\n").encode())
    reader.stdin.flush()
    header = reader.stdout.readline().split()
    if len(header) != 3 or header[1] != b"blob":
        raise ValueError("cannot read staged object")
    size = int(header[2])
    data = reader.stdout.read(min(size, LIMIT + 1))
    remaining = size - len(data)
    while remaining:
        block = reader.stdout.read(min(remaining, 65536))
        if not block:
            raise ValueError("truncated Git object")
        remaining -= len(block)
    if reader.stdout.read(1) != b"\n":
        raise ValueError("invalid Git object boundary")
    return data


def check(history=False):
    if git("rev-parse", "--show-prefix").strip():
        raise ValueError("run from the repository root")
    if history and git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ValueError("history scan requires a full clone")
    revisions = git("rev-list", "--all").decode().splitlines() if history else [None]
    seen = set()
    failed = 0
    uploads = set()
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as reader:
        for rev in revisions:
            for name, mode, oid in records(rev):
                key = (name, mode, oid)
                if key in seen:
                    continue
                seen.add(key)
                if mode not in ("100644", "100755"):
                    reason = "symlink or submodule requires review"
                else:
                    data = read_blob(reader, oid)
                    legacy = history and name == ".github/workflows/driverkit.yml" and oid in LEGACY_UPLOADS
                    reason = inspect(name, data, legacy_upload=legacy)
                    if legacy:
                        uploads.add(oid)
                if reason:
                    print(f"REVIEW {(rev or 'index')[:10]} {name!r}: {reason}")
                    failed += 1
        reader.stdin.close()
        if reader.wait():
            raise ValueError("git cat-file failed")
    if not seen:
        raise ValueError("nothing to scan")
    print(f"Checked {len(seen)} path versions across {len(revisions)} trees; flagged {failed}.")
    if uploads:
        print(f"Historical upload workflows: {len(uploads)} versions. Audit Actions separately.")
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", action="store_true", help="inspect all local Git refs instead of the index")
    try:
        sys.exit(check(parser.parse_args().history))
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"Publication scan incomplete: {e}")
