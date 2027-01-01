"""Checks for the bounded APFS object-map and filesystem tree walker."""
from io import BytesIO
import os
from pathlib import Path
import struct
import unittest

from tools.inspect_apfs import (Container, MAX_HEIGHT, MAX_KEYS, MAX_NODES,
                                checksum, inspect_apfs, record_key, walk_tree)


def node(oid, level, entries, footer=None, fixed=False):
    """Build just the records and tree header, without a container."""
    block = bytearray(4096)
    flags = bool(footer) | (2 if level == 0 else 0) | (4 if fixed else 0)
    stride = 4 if fixed else 8
    table_len = stride * len(entries)
    struct.pack_into("<QQIIHHIHH", block, 8, oid, 1, 2 if footer else 3, 14,
                     flags, level, len(entries), 0, table_len)
    if footer:
        struct.pack_into("<6I2Q", block, 4056, 16 if fixed else 64, 4096,
                         16 if fixed else 0, 16 if fixed else 0, 16, 16, *footer)
    end = 4056 if footer else 4096
    ko = vo = 0
    for i, (key, value) in enumerate(entries):
        if isinstance(value, int):
            value = struct.pack("<Q", value)
        vo += len(value)
        if fixed:
            struct.pack_into("<HH", block, 56 + i*stride, ko, vo)
        else:
            struct.pack_into("<4H", block, 56 + i*stride, ko, len(key), vo, len(value))
        offset = 56 + table_len + ko
        block[offset:offset+len(key)] = key
        block[end-vo:end-vo+len(value)] = value
        ko += len(key)
    return bytes(block)


def sample():
    first, second = record_key(3, 2), record_key(3, 17)
    return {10: node(10, 2, [(first, 11)], (2, 4)),
            11: node(11, 1, [(first, 12), (second, 13)]),
            12: node(12, 0, [(first, b"one")]),
            13: node(13, 0, [(second, b"two")])}


class TreeWalk(unittest.TestCase):
    def test_three_levels(self):
        blocks = sample()
        self.assertEqual(walk_tree(blocks[10], False, blocks.__getitem__),
                         [(record_key(3, 2), b"one"), (record_key(3, 17), b"two")])

    def test_object_map_child_pointer_is_eight_bytes(self):
        key = struct.pack("<QQ", 20, 1)
        item = key, struct.pack("<IIQ", 0, 4096, 103)
        root = node(70, 1, [(key, 71)], (1, 2), fixed=True)
        child = node(71, 0, [item], fixed=True)
        self.assertEqual(walk_tree(root, True, {71: child}.__getitem__), [item])

    def test_malformed_nodes(self):
        for oid, at, fmt, value, reason in [
                (10, 34, "H", MAX_HEIGHT, "footer"),
                (10, 4080, "Q", MAX_KEYS + 1, "footer"),
                (10, 4088, "Q", MAX_NODES + 1, "footer"),
                (10, 4080, "Q", 3, "totals"),
                (10, 4088, "Q", 5, "totals"),
                (10, 62, "H", 4, "child reference"),
                (10, 4048, "Q", 10, "repeated"),
                (11, 4080, "Q", 12, "repeated"),
                (11, 32, "H", 1, "flags"),
                (11, 34, "H", 0, "level"),
                (11, 16, "Q", 2, "future"),
                (12, 60, "H", 0, "record bounds"),
                (13, 64, "Q", 9, "separator")]:
            with self.subTest(oid=oid, offset=at, value=value):
                blocks = sample()
                changed = bytearray(blocks[oid])
                struct.pack_into("<" + fmt, changed, at, value)
                blocks[oid] = bytes(changed)
                with self.assertRaisesRegex(ValueError, reason):
                    walk_tree(blocks[10], False, blocks.__getitem__)

    def test_reversed_branches_with_matching_separators(self):
        blocks = sample()
        a, b = record_key(3, 17), record_key(3, 2)
        blocks[10] = node(10, 2, [(a, 11)], (2, 4))
        blocks[11] = node(11, 1, [(a, 13), (b, 12)])
        with self.assertRaisesRegex(ValueError, "unordered"):
            walk_tree(blocks[10], False, blocks.__getitem__)


@unittest.skipUnless(os.environ.get("UMI26_TEST_APFS_TREE"), "set UMI26_TEST_APFS_TREE to tree.apfs")
class GeneratedTree(unittest.TestCase):
    def setUp(self):
        self.path = Path(os.environ["UMI26_TEST_APFS_TREE"])
        self.assertTrue(self.path.is_file())
        self.assertEqual(self.path.stat().st_size, 4522 * 4096)

    def test_all_paths_and_wrong_parents(self):
        result = inspect_apfs(self.path, check_tree=True)
        self.assertEqual((result["files_checked"], result["file_bytes"]), (2000, 9000000))
        self.assertEqual(result["volumes"][0], dict(slot=0, tree_height=3, tree_nodes=155,
                                                  tree_records=8084, root_inode=2))
        with self.path.open("rb") as stream:
            container = Container(stream, self.path.stat().st_size)
            container.report()
            for path in ("/D00/DATA/F1999.TXT", "/D19/DATA/F2000.TXT", "/DATA/F0000.TXT"):
                with self.assertRaises(FileNotFoundError):
                    container.read_file(path)

    def test_invalid_physical_and_virtual_children(self):
        # These are specific block numbers in the generated test container.
        # Mutate only a memory copy. Recompute checksums for semantic faults.
        raw = self.path.read_bytes()
        for block, offset, value in [(66, 0, None), (69, 0, None), (222, 0, None),
                                     (65, 4048, 4522), (68, 4048, 0xffffffffffffffff),
                                     (69, 4088, 1029), (71, 8, 1025)]:
            with self.subTest(block=block, offset=offset):
                start = block * 4096
                data = bytearray(raw[start:start+4096])
                if value is None:
                    data[0] ^= 1
                else:
                    struct.pack_into("<Q", data, offset, value)
                    data[:8] = checksum(data)
                with BytesIO(raw) as stream:
                    stream.seek(start)
                    stream.write(data)
                    stream.seek(0)
                    container = Container(stream, len(raw))
                    with self.assertRaises(ValueError):
                        container.report()
                    self.assertFalse(container.trees)
