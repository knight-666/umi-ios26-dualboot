"""Cross-check an existing UMI diagnostic link and replacement board objects."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
import subprocess

if __package__:
    from .link_gaps import unresolved
else:
    from link_gaps import unresolved


def symbols(nm, path):
    text = subprocess.check_output([nm, "-A", "-g", str(path)], text=True)
    refs, definitions = defaultdict(set), defaultdict(set)
    for line in text.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"(.+?):\s+(?:[0-9a-fA-F]+\s+)?(\S)\s+(\S+)", line)
        if not match:
            raise ValueError("unexpected llvm-nm output")
        loc, kind, name = match.groups()
        member = Path(loc.split(":")[-1]).name
        if kind == "U":
            refs[name].add(member)
        elif kind in "TDSBC":
            definitions[name].add(member)
    if not definitions:
        raise ValueError("no global definitions in input")
    return refs, definitions


def reconcile(gaps, refs, definitions, exports):
    totals = Counter()
    for name, (export, objects) in gaps.items():
        if name in definitions or set(objects) != refs.get(name, set()):
            raise ValueError(f"archive disagrees with linker for {name}")
        if (name in exports) != export:
            raise ValueError(f"export list disagrees with linker for {name}")
        totals["object" if objects else "export only"] += 1
    return totals


def check_board(refs, definitions, replacements):
    names = set(replacements)
    old = {s for s, owners in definitions.items() if owners & names}
    new = set()
    needed = set()
    for member, (imports, provided) in replacements.items():
        if not provided or any(definitions.get(s) != {member} for s in provided):
            raise ValueError(f"unexpected board definitions in {member}")
        new.update(provided)
        needed.update(imports)
    if old != new:
        raise ValueError("replacement board would drop definitions")
    available = new | {s for s, owners in definitions.items() if owners - names}
    if needed - available:
        raise ValueError(f"unresolved replacement imports: {sorted(needed - available)}")
    if not refs.get("_umi26_check_early", set()) - names:
        raise ValueError("missing call to UMI early checks")
    return len(needed), len(new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("log", "archive", "exports", "board"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--nm", default="llvm-nm")
    args = parser.parse_args()
    gaps = unresolved(args.log)
    refs, definitions = symbols(args.nm, args.archive)
    exports = {s.strip() for s in args.exports.read_text().splitlines()}
    totals = reconcile(gaps, refs, definitions, exports)
    board = {name: symbols(args.nm, args.board / name)
             for name in ("umi26_early.o", "umi26_board.o")}
    imports, provided = check_board(refs, definitions, board)
    print(f"Original diagnostics: {dict(totals)}")
    print(f"UMI board: {imports} imports accounted for, {provided} definitions preserved.")
    print("Symbol names only. No relink, ABI or hardware validation.")


if __name__ == "__main__":
    main()
