"""Read small APFS v2 test containers and optionally verify a known file.

Only raw regular files, contiguous checkpoint areas, single-block objects
and single-leaf trees. The default check ends at the root directory inode.
No decryption, operating system mounts, repair or boot tests.
Layout: https://developer.apple.com/support/downloads/Apple-File-System-Reference.pdf
"""
import argparse
import json
import os
from pathlib import Path
import stat
import struct

NX = 0x80000001
PHYSICAL = 0x40000000
READ_LIMIT = 64 << 20


def check(condition, message):
    if not condition:
        raise ValueError(message)


def checksum(block):
    """APFS Fletcher-64 over little-endian words after the checksum."""
    a = b = 0
    for word, in struct.iter_unpack("<I", memoryview(block)[8:]):
        a += word
        b += a
    mod = 0xffffffff
    low = mod - (a + b) % mod
    return struct.pack("<II", low, mod - (a + low) % mod)


def u64(data, offset):
    return struct.unpack_from("<Q", data, offset)[0]


def check_object(block, oid, kind, subtype, max_xid):
    identity, xid, obj_type, sub = struct.unpack_from("<QQII", block, 8)
    check((identity, obj_type, sub) == (oid, kind, subtype) and 0 < xid <= max_xid,
          "unexpected object identity, type or transaction")
    check(checksum(block) == block[:8], "APFS object checksum mismatch")
    return xid


def leaf_records(block, fixed):
    """Decode offsets relative to the key area and the end of the values."""
    flags, level, count, start, size = struct.unpack_from("<HHIHH", block, 32)
    stride = 4 if fixed else 8
    check(level == 0 and flags == (7 if fixed else 3), "expected a single-leaf B-tree")
    node_size, ks, vs, _, _, keys, nodes = struct.unpack_from("<IIIIIQQ", block, len(block)-36)
    check(node_size == len(block) and nodes == 1 and count == keys and
          (ks, vs) == ((16, 16) if fixed else (0, 0)), "invalid B-tree footer")
    table = 56 + start
    base, end = table + size, len(block) - 40
    check(base <= end and 0 < count * stride <= size, "invalid B-tree table")
    spans, pairs = [], []
    for pos in range(table, table + count * stride, stride):
        if fixed:
            ko, vo = struct.unpack_from("<HH", block, pos)
        else:
            ko, ks, vo, vs = struct.unpack_from("<HHHH", block, pos)
        k, v = base + ko, end - vo
        check(ks >= 8 and vs > 0 and k + ks <= end and base <= v and v + vs <= end,
              "invalid B-tree record bounds")
        spans.extend(((k, k + ks), (v, v + vs)))
        pairs.append((block[k:k+ks], block[v:v+vs]))
    spans.sort()
    check(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), "overlapping B-tree records")
    return pairs


def record_key(kind, oid):
    return struct.pack("<Q", (kind << 60) | oid)


def find_child(records, features, parent, name):
    """The small trees are scanned by name, never by a hash match alone."""
    prefix = record_key(9, parent)
    matches = []
    for key, value in records.items():
        if not key.startswith(prefix):
            continue
        start = 12 if features & 9 else 10
        check(len(key) >= start + 2, "truncated directory key")
        length = int.from_bytes(key[8:start], "little")
        if start == 12:
            length &= 0x3ff
        entry = key[start:-1]
        check(length == len(entry) + 1 and not key[-1] and entry.isascii() and
              b"\x00" not in entry and b"/" not in entry, "invalid or unsupported directory entry")
        if (entry.lower() == name.lower() if features & 1 else entry == name):
            matches.append(value)
    if not matches:
        raise FileNotFoundError("APFS component not found")
    check(len(matches) == 1 and len(matches[0]) == 18, "ambiguous or extended directory record")
    entry = matches[0]
    return u64(entry, 0), struct.unpack_from("<H", entry, 16)[0]


def stream_size(inode, block_size):
    # Inode extended fields contain an array of descriptors followed by
    # eight-byte-aligned data. File bytes end before the allocation padding.
    check(len(inode) >= 96, "missing extended fields")
    count, used = struct.unpack_from("<HH", inode, 92)
    offset = 96 + count * 4
    check(offset + used == len(inode), "invalid extended field length")
    fields = {}
    for i in range(count):
        kind, _, length = struct.unpack_from("<BBH", inode, 96 + 4*i)
        check(kind in (4, 8) and kind not in fields and length and offset + length <= len(inode),
              "unsupported or duplicate inode field")
        fields[kind] = inode[offset:offset+length]
        offset += (length + 7) & ~7
    check(offset == len(inode) and len(fields.get(8, b"")) == 40, "missing file data stream")
    size, alloc, crypto = struct.unpack_from("<QQQ", fields[8])
    check(0 < size <= 1 << 20 and alloc == ((size + block_size - 1)//block_size)*block_size
          and not crypto, "unsupported file size, allocation or encryption")
    return size, alloc


class Container:
    def __init__(self, source, length):
        self.source = source
        head = source.read(48)
        check(len(head) == 48 and head[32:36] == b"NXSB", "expected a raw APFS container")
        self.size, self.count = struct.unpack_from("<IQ", head, 36)
        check(self.size in (4096, 8192, 16384, 32768, 65536), "invalid block size")
        check(0 < self.count * self.size <= length, "container exceeds file bounds")
        self.metadata, self.trees = set(), {}
        self.remaining = READ_LIMIT
        self.zero = self.block(0)
        check_object(self.zero, 1, NX, 0, 2**64 - 1)
        check(u64(self.zero, 64) == 2, "expected single-device APFS v2")
        self.desc, self.data, self.db, self.ab = struct.unpack_from("<IIQQ", self.zero, 104)
        check((self.desc | self.data) < 1 << 31, "noncontiguous checkpoint areas unsupported")
        check(self.desc >= 2 and self.data and self.db > 0 and self.ab > 0 and
              max(self.db + self.desc, self.ab + self.data) <= self.count and
              (self.db + self.desc <= self.ab or self.ab + self.data <= self.db),
              "invalid checkpoint areas")
        check(self.desc * self.size <= READ_LIMIT // 4, "descriptor scan exceeds limit")

    def block(self, at, metadata=True):
        check(0 <= at < self.count, "block outside container")
        if metadata:
            self.metadata.add(at)
        self.remaining -= self.size
        check(self.remaining >= 0, "read limit reached")
        self.source.seek(at * self.size)
        data = self.source.read(self.size)
        check(len(data) == self.size, "short block read")
        return data

    def checkpoint(self):
        # Block zero may be stale. Its ring indices have no defined meaning.
        candidates = {}
        self.bad_superblocks = 0
        for i in range(self.desc):
            nx = self.block(self.db + i)
            if nx[32:36] != b"NXSB":
                continue
            if checksum(nx) != nx[:8]:
                self.bad_superblocks += 1
                continue
            xid = check_object(nx, 1, NX, 0, 2**64 - 1)
            check(nx[32:48] == self.zero[32:48] and nx[64:88] == self.zero[64:88]
                  and nx[104:128] == self.zero[104:128], "checkpoint geometry or container mismatch")
            check(xid not in candidates, "duplicate checkpoint transaction")
            candidates[xid] = i
        check(candidates, "no checksummed checkpoint found")
        self.xid = max(candidates)
        pos = candidates[self.xid]
        nx = self.block(self.db + pos)
        check(check_object(nx, 1, NX, 0, self.xid) == self.xid, "checkpoint changed")
        dn, an, di, dl, ai, al = struct.unpack_from("<6I", nx, 128)
        check(di < self.desc and 2 <= dl <= self.desc and
              dn == (di + dl) % self.desc == (pos + 1) % self.desc and
              ai < self.data and 0 < al <= self.data and an == (ai + al) % self.data,
              "invalid checkpoint ring")
        # Reject a broken map rather than silently reporting a different transaction.
        mapped, locations = {}, set()
        for j in range(dl - 1):
            num = self.db + (di + j) % self.desc
            cpm = self.block(num)
            xid = check_object(cpm, num, PHYSICAL | 12, 0, self.xid)
            flags, n = struct.unpack_from("<II", cpm, 32)
            check(xid == self.xid and flags == int(j == dl - 2) and 0 < n <= (self.size - 40)//40,
                  "invalid checkpoint map")
            for off in range(40, 40 + n*40, 40):
                kind, sub, length, _, fs, oid, addr = struct.unpack_from("<4I3Q", cpm, off)
                check(kind >> 16 == 0x8000 and fs == 0 and length == self.size,
                      "unsupported ephemeral object layout")
                check(self.ab <= addr < self.ab + self.data and (addr - self.ab - ai) % self.data < al,
                      "mapping outside active checkpoint data")
                check(oid and oid not in mapped and addr not in locations, "duplicate checkpoint mapping")
                check_object(self.block(addr), oid, kind, sub, self.xid)
                mapped[oid] = kind
                locations.add(addr)
        check(mapped.get(u64(nx, 152)) == 0x80000005 and mapped.get(u64(nx, 168)) == 0x80000011,
              "missing space manager or reaper mapping")
        return nx

    def object_map(self, addr):
        om = self.block(addr)
        xid = check_object(om, addr, PHYSICAL | 11, 0, self.xid)
        tree_type, = struct.unpack_from("<I", om, 40)
        check(tree_type == PHYSICAL | 2, "unsupported object map tree")
        root = u64(om, 48)
        node = self.block(root)
        version = check_object(node, root, PHYSICAL | 2, 11, xid)
        objects = {}
        previous = (0, 0)
        for k, v in leaf_records(node, fixed=True):
            oid, tx = struct.unpack("<QQ", k)
            check(oid and 0 < tx <= version and (oid, tx) > previous, "invalid object map keys")
            previous = oid, tx
            # Ordered by object and then transaction. A tombstone supersedes older entries.
            objects[oid] = (tx, *struct.unpack("<IIQ", v))
        return objects

    def resolve(self, objects, oid, kind, subtype):
        check(oid in objects, "object missing from map")
        tx, flags, size, at = objects[oid]
        check(flags == 0 and size == self.size, "unsupported object flags or size")
        data = self.block(at)
        check(check_object(data, oid, kind, subtype, tx) == tx, "object map transaction mismatch")
        return data

    def volume(self, objects, index, oid):
        vol = self.resolve(objects, oid, 13, 0)
        check(struct.unpack_from("<4sI", vol, 32) == (b"APSB", index), "bad volume header")
        check(u64(vol, 264) & 0x9 == 1, "encrypted volume unsupported")
        check(u64(vol, 56) & ~0x9 == 0, "sealed or unsupported volume features")
        check(struct.unpack_from("<I", vol, 116)[0] == 2, "unsupported root tree type")
        tree = self.resolve(self.object_map(u64(vol, 128)), u64(vol, 136), 2, 14)
        records = leaf_records(tree, fixed=False)
        roots = [v for k, v in records if k == struct.pack("<Q", (3 << 60) | 2)]
        check(len(roots) == 1 and len(roots[0]) >= 92 and u64(roots[0], 0) == 1 and
              stat.S_ISDIR(struct.unpack_from("<H", roots[0], 80)[0]), "invalid root directory inode")
        check(len(dict(records)) == len(records), "duplicate filesystem keys")
        self.trees[index] = (u64(vol, 56), dict(records))
        return {"slot": index, "root_inode": 2, "tree_records": len(records)}

    def read_file(self, path, slot=0):
        """Restricted to nonempty plain files in small synthetic volumes."""
        check(slot in self.trees and path.isascii() and path.startswith("/") and len(path) <= 1024,
              "expected an absolute ASCII path in a verified volume")
        names = path[1:].encode("ascii").split(b"/")
        check(len(names) <= 32 and all(0 < len(n) <= 255 and n not in (b".", b"..") and
              b"\x00" not in n for n in names), "invalid path component")
        features, records = self.trees[slot]
        parent, visited = 2, {2}
        for i, name in enumerate(names):
            oid, kind = find_child(records, features, parent, name)
            check(2 < oid < 1 << 60 and oid not in visited, "directory cycle or invalid inode")
            visited.add(oid)
            inode = records.get(record_key(3, oid), b"")
            check(len(inode) >= 92 and u64(inode, 0) == parent and u64(inode, 8) == oid,
                  "missing inode, wrong parent or shared data stream")
            mode = struct.unpack_from("<H", inode, 80)[0]
            if i + 1 < len(names):
                check(kind == 4 and stat.S_ISDIR(mode), "expected a directory")
            else:
                check(kind == 8 and stat.S_ISREG(mode) and
                      struct.unpack_from("<I", inode, 56)[0] == 1 and
                      not struct.unpack_from("<I", inode, 68)[0] & 0x20,
                      "expected an uncompressed regular file with one link")
            parent = oid
        size, allocated = stream_size(inode, self.size)
        check(records.get(record_key(6, oid)) == struct.pack("<I", 1), "shared or missing stream")
        extents = []
        for key, value in records.items():
            if key.startswith(record_key(8, oid)):
                check(len(key) == 16 and len(value) == 24, "malformed extent")
                extents.append((u64(key, 8), *struct.unpack("<QQQ", value)))
        blocks, seen = [], set()
        for logical, length, start, crypto in sorted(extents):
            check(logical == len(blocks)*self.size and 0 < length <= allocated - logical and
                  not length % self.size and not crypto and 0 < start <= self.count - length//self.size,
                  "unexpected extent flags, hole, overlap, encryption or bounds")
            for addr in range(start, start + length//self.size):
                check(addr not in seen and addr not in self.metadata and
                      not self.ab <= addr < self.ab + self.data, "extent overlaps metadata or another extent")
                seen.add(addr)
                blocks.append(addr)
        check(len(blocks)*self.size == allocated, "incomplete file extent coverage")
        return b"".join(self.block(b, metadata=False) for b in blocks)[:size]

    def report(self):
        self.trees.clear()
        nx = self.checkpoint()
        limit, = struct.unpack_from("<I", nx, 180)
        slots = struct.unpack_from("<100Q", nx, 184)
        ids = [o for o in slots if o]
        check(1 <= limit <= 100 and not any(slots[limit:]) and ids and len(ids) == len(set(ids)),
              "invalid volume slots")
        objects = self.object_map(u64(nx, 160))
        return {"scope": "root-inode-metadata-only", "block_size": self.size,
                "block_count": self.count, "checkpoint_xid": self.xid,
                "skipped_bad_nx_checksums": self.bad_superblocks,
                "volumes": [self.volume(objects, i, o) for i, o in enumerate(slots) if o]}


def inspect_apfs(path, check_umi=False, check_alternate=False):
    check(not (check_umi and check_alternate), "select one test layout")
    path = Path(path)
    check(path.is_file(), "expected a regular file")
    with path.open("rb") as source:
        info = os.fstat(source.fileno())
        check(stat.S_ISREG(info.st_mode), "expected a regular file")
        container = Container(source, info.st_size)
        result = container.report()
        if check_umi or check_alternate:
            name = "/SYS/INIT" if check_alternate else "/BOOT/UMI26.TXT"
            data = container.read_file(name)
            check(data == bytes(65 + i % 26 for i in range(5000)), "fixture bytes differ")
            result.update(scope="verified-test-file", path=name, file_bytes=len(data))
            if check_alternate:
                check(container.read_file("/SYS/ALPHA.TXT") == b"X" * 4096, "sibling file differs")
                result.update(sibling_bytes=4096)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    fixture = parser.add_mutually_exclusive_group()
    fixture.add_argument("--check-umi", action="store_true",
                         help="verify the generated /BOOT/UMI26.TXT on volume 0")
    fixture.add_argument("--check-alternate", action="store_true",
                         help="verify /SYS/INIT and its sibling ALPHA.TXT on volume 0")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_apfs(args.image, args.check_umi, args.check_alternate), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
