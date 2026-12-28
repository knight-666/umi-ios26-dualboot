"""Compare two Theos ld64 logs. Keep export requirements in the inventory."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import re

if __package__:
    from .report_umi_xnu import arm64_kind, EXTRA, make_archive
else:
    from report_umi_xnu import arm64_kind, EXTRA, make_archive


def unresolved(log):
    text = log.read_text()
    if ("Undefined symbols for architecture arm64:" not in text or
            "ld: symbol(s) not found for architecture arm64" not in text):
        raise ValueError("incomplete or unexpected link failure")
    blocks = re.findall(r'^  "([^"]+)", referenced from:\n((?:^    [^\n]+\n)*)', text, re.M)
    result = {}
    for symbol, refs in blocks:
        objects = sorted(set(re.findall(r' in ([^\s]+)', refs)))
        exported = "-exported_symbol" in refs
        if symbol in result or not (objects or exported):
            raise ValueError(f"unrecognized or duplicate reference: {symbol}")
        result[symbol] = (exported, objects)
    if not result or len(result) != len(re.findall(r'^  "', text, re.M)):
        raise ValueError("incomplete symbol list")
    return result


def category(symbol):
    if symbol.startswith("_pmap_"):
        return "pmap"
    if "IOUnifiedAddressTranslator" in symbol:
        return "IOUnifiedAddressTranslator"
    if symbol.startswith("_sptm_gen3dart_"):
        return "gen3dart"
    return "other"


def compare(before, after, output):
    old = unresolved(before)
    new = unresolved(after)
    with output.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["符号", "分类", "本轮状态", "链接器列出导出要求", "链接器列出的引用文件"])
        for symbol in sorted(new):
            exported, objects = new[symbol]
            writer.writerow([symbol, category(symbol), "仍缺失" if symbol in old else "新增",
                             "是" if exported else "否", " ".join(objects)])
    print(f"Unresolved: {len(old)} -> {len(new)}. Removed: {len(old.keys() - new.keys())}."
          f" Added: {len(new.keys() - old.keys())}.")
    print("By name:", dict(Counter(category(s) for s in new)))
    print("Only export reference shown:", sum(not refs for _, refs in new.values()))


def archive_list(lab, filelist, dest, ar):
    entries = [Path(p) for p in filelist.read_text().splitlines()]
    build = lab / "release/BUILD/obj/RELEASE_ARM64_UMI"
    entries.extend(build / name for name in EXTRA)
    if (len(set(entries)) != len(entries) or
            any(not p.is_absolute() or not p.resolve().is_relative_to(lab)
                or arm64_kind(p) != 1 for p in entries)):
        raise ValueError("expected unique arm64 objects from this lab")
    if sum(p.name.endswith(".iig.cpo") for p in entries) != 19:
        raise ValueError("missing IIG inputs")
    make_archive(entries, dest, ar)
    print("Verified archive members:", len(entries))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--filelist", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--ar", default="llvm-ar-18")
    args = parser.parse_args()
    if bool(args.filelist) != bool(args.archive):
        parser.error("--filelist and --archive must be paired")
    compare(args.before, args.after, args.output)
    if args.archive:
        archive_list(Path.cwd(), args.filelist, args.archive, args.ar)
