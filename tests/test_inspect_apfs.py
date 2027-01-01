"""Small hand-built APFS *metadata* fixtures. They aren't mountable volumes."""
from io import BytesIO
from pathlib import Path
import struct
import tempfile
import unittest

from tools.inspect_apfs import Container, checksum, inspect_apfs


def put(buf, at, fmt, *values):
    struct.pack_into("<" + fmt, buf, at, *values)


def fixture(size=4096):
    blocks = [bytearray(size) for _ in range(13)]

    def obj(i, oid, obj_type, sub=0, xid=1):
        put(blocks[i], 8, "QQII", oid, xid, obj_type, sub)
        return blocks[i]

    # Block zero locates the ring. Two transactions, newest wraps from 4 to 1.
    for i, tx, first in [(0, 1, 0), (3, 1, 1), (1, 2, 3)]:
        nx = obj(i, 1, 0x80000001, xid=tx)
        put(nx, 32, "4sIQ", b"NXSB", size, len(blocks))
        put(nx, 64, "Q", 2)
        put(nx, 104, "IIQQ", 4, 2, 1, 5)
        if i:
            put(nx, 128, "6I", (first+2) % 4, 0, first, 2, 0, 2)
        put(nx, 152, "QQQ", 1024, 7, 1025)
        put(nx, 180, "IQ", 1, 123)
    for i, tx in [(2, 1), (4, 2)]:
        cp = obj(i, i, 0x4000000c, xid=tx)
        put(cp, 32, "II", 1, 2)
        put(cp, 40, "4I3Q", 0x80000005, 0, size, 0, 0, 1024, 5)
        put(cp, 80, "4I3Q", 0x80000011, 0, size, 0, 0, 1025, 6)
    obj(5, 1024, 0x80000005)
    obj(6, 1025, 0x80000011)

    for i, oid, address in [(7, 123, 9), (10, 124, 12)]:
        om = obj(i, i, 0x4000000b)
        put(om, 40, "IIQ", 0x40000002, 0, i+1)
        node = obj(i+1, i+1, 0x40000002, 11)
        put(node, 32, "HHIHH", 7, 0, 1, 0, 4)
        put(node, 56, "HHQQ", 0, 16, oid, 1)
        put(node, size-56, "IIQ", 0, size, address)
        put(node, size-40, "6I2Q", 16, size, 16, 16, 16, 16, 1, 1)
    vol = obj(9, 123, 13)
    put(vol, 32, "4sI", b"APSB", 0)
    put(vol, 116, "I", 2)
    put(vol, 128, "QQ", 10, 124)
    put(vol, 264, "Q", 1)
    tree = obj(12, 124, 2, 14)
    put(tree, 32, "HHIHH", 3, 0, 1, 0, 8)
    put(tree, 56, "HHHHQ", 0, 8, 92, 92, (3 << 60) | 2)
    put(tree, size-132, "QQ", 1, 2)
    put(tree, size-52, "H", 0o40755)
    put(tree, size-40, "6I2Q", 64, size, 0, 0, 8, 92, 1, 1)
    return blocks


def encode(blocks):
    for b in blocks:
        b[:8] = checksum(b)
    return b"".join(blocks)


def read(data):
    return Container(BytesIO(data), len(data)).report()


class APFSInspectTest(unittest.TestCase):
    def test_known_sum(self):
        # Two 32-bit words, cumulative sums 3 and 4.
        self.assertEqual(checksum(struct.pack("<QII", 0, 1, 2)),
                         struct.pack("<II", 0xfffffff8, 4))

    def test_sizes_and_newest_wrapped_checkpoint(self):
        for size in (4096, 16384, 65536):
            report = read(encode(fixture(size)))
            self.assertEqual(report["block_size"], size)
            self.assertEqual(report["checkpoint_xid"], 2)
            self.assertEqual(report["scope"], "root-inode-metadata-only")
            self.assertEqual(report["volumes"], [{"slot": 0, "root_inode": 2, "tree_records": 1}])

    def test_regular_file_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.raw"
            data = encode(fixture())
            path.write_bytes(data)
            self.assertEqual(inspect_apfs(path)["checkpoint_xid"], 2)
            self.assertEqual(path.read_bytes(), data)
            with self.assertRaises(ValueError):
                inspect_apfs(d)

    def test_partial_image(self):
        raw = encode(fixture())
        for end in (0, 40, 4095, len(raw)-1):
            with self.assertRaises(ValueError):
                read(raw[:end])

    def test_stale_block_zero_and_damaged_checkpoint(self):
        data = bytearray(encode(fixture()))
        data[4096] ^= 1
        report = read(data)
        self.assertEqual(report["checkpoint_xid"], 1)
        self.assertEqual(report["skipped_bad_nx_checksums"], 1)
        data[3 * 4096] ^= 1
        with self.assertRaisesRegex(ValueError, "no checksummed checkpoint"):
            read(data)

    def test_checksum_every_object_traversed(self):
        src = encode(fixture())
        for i in (0, 4, 5, 6, 7, 8, 9, 10, 11, 12):
            with self.subTest(block=i), self.assertRaisesRegex(ValueError, "checksum"):
                data = bytearray(src)
                data[i * 4096 + 888] ^= 1
                read(data)

    def test_corrupt_or_unsupported_checksummed_metadata(self):
        for block, at, fmt, value in [
            (0, 32, "4s", b"fake"), (0, 36, "I", 1024), (0, 40, "Q", 2**64-1),
            (0, 64, "Q", 0x102), (0, 104, "I", 0x80000001), (0, 120, "Q", 4),
            (1, 72, "Q", 123), (1, 128, "I", 0), (1, 140, "I", 1),
            (1, 160, "Q", 13), (1, 180, "I", 101), (1, 184, "Q", 999),
            (4, 16, "Q", 1), (4, 32, "I", 0), (4, 36, "I", 2048), (4, 72, "Q", 7),
            (4, 48, "I", 8192), (4, 112, "Q", 5), (5, 8, "Q", 1023), (6, 16, "Q", 3),
            (7, 48, "Q", 2**64-1), (8, 34, "H", 1), (8, 36, "I", 2048),
            (8, 56, "H", 4090), (8, 58, "H", 0), (8, 4040, "I", 1),
            (8, 4040, "I", 4), (8, 4044, "I", 1024), (8, 4048, "Q", 13),
            (9, 32, "4s", b"bad!"), (9, 36, "I", 42), (9, 56, "Q", 0x20),
            (9, 264, "Q", 0), (9, 264, "Q", 9), (11, 60, "Q", 123), (12, 32, "H", 1),
            (12, 60, "H", 3992), (12, 64, "Q", (3 << 60) | 3), (12, 4044, "H", 0o100644),
        ]:
            with self.subTest(block=block, offset=at, value=value), self.assertRaises(ValueError):
                blocks = fixture()
                put(blocks[block], at, fmt, value)
                read(encode(blocks))

    def test_read_budget(self):
        data = encode(fixture())
        container = Container(BytesIO(data), len(data))
        container.remaining = 4096
        with self.assertRaisesRegex(ValueError, "read limit"):
            container.report()


TEST_PATH = "/BOOT/UMI26.TXT"
TEST_BYTES = (b"ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 193)[:5000]


def file_records(features=0, nested=False):
    """Independent, editable leaf records for a two-component test path."""
    def key(kind, oid):
        return struct.pack("<Q", kind << 60 | oid)

    def child(parent, oid, name, kind):
        # Include nonzero hash bits for the hashed layout. The reader must
        # compare actual names even when the hash bits are identical.
        length = len(name) + 1
        field = struct.pack("<I", 0xabcd0000 | length) if features & 9 else struct.pack("<H", length)
        return key(9, parent) + field + name + b"\0", bytearray(struct.pack("<QQH", oid, 0, kind))

    def inode(parent, oid, mode):
        value = bytearray(92)
        put(value, 0, "QQ", parent, oid)
        put(value, 56, "I", 1)
        put(value, 80, "H", mode)
        return key(3, oid), value

    def extent(offset, start):
        return (key(8, 20) + struct.pack("<Q", offset),
                bytearray(struct.pack("<QQQ", 4096, start, 0)))

    file = inode(19, 20, 0o100644)
    # Two extended fields. The ten-byte filename takes sixteen bytes on disk.
    file[1].extend(struct.pack("<HHBBHBBH16s5Q", 2, 56, 4, 0, 10, 8, 0, 40,
                               b"UMI26.TXT", 5000, 8192, 0, 0, 0))
    parent = 18 if nested else 2
    records = {"root": inode(1, 2, 0o40755)}
    if nested:
        records["efi"] = child(2, parent, b"EFI", 4)
        records["efi_inode"] = inode(2, parent, 0o40755)
    records.update({
        "boot": child(parent, 19, b"BOOT", 4),
        "directory": inode(parent, 19, 0o40755),
        "name": child(19, 20, b"UMI26.TXT", 8),
        "file": file,
        "refs": (key(6, 20), bytearray(struct.pack("<I", 1))),
        "first": extent(0, 15),
        "second": extent(4096, 13),
    })
    return records


def file_image(features=0, records=None):
    blocks = fixture()
    for idx in (0, 1, 3):
        put(blocks[idx], 40, "Q", 16)
    put(blocks[9], 56, "Q", features)
    if records is None:
        records = file_records(features)
    tree = blocks[12]
    tree[32:] = bytes(4096-32)
    n = len(records)
    put(tree, 32, "HHIHH", 3, 0, n, 0, 8*n)
    base, end = 56 + 8*n, 4096 - 40
    ko = vo = 0
    for i, (key, value) in enumerate(records.values()):
        vo += len(value)
        put(tree, 56 + i*8, "HHHH", ko, len(key), vo, len(value))
        tree[base+ko:base+ko+len(key)] = key
        tree[end-vo:end-vo+len(value)] = value
        ko += len(key)
    put(tree, end, "6I2Q", 64, 4096, 0, 0, 32, 160, n, 1)
    # Only metadata blocks have object headers. The two data blocks are in
    # reverse physical order with a gap and nonzero allocation padding.
    return (encode(blocks) + TEST_BYTES[4096:].ljust(4096, b"!") +
            b"?" * 4096 + TEST_BYTES[:4096])


def opened_image(raw):
    container = Container(BytesIO(raw), len(raw))
    container.report()
    return container


class APFSFileTest(unittest.TestCase):
    def test_file_layouts_and_case(self):
        for flags in (0, 1, 8, 9):
            with self.subTest(features=flags):
                raw = file_image(flags)
                c = Container(BytesIO(raw), len(raw))
                with self.assertRaises(ValueError):
                    c.read_file(TEST_PATH)
                c.report()
                metadata = c.metadata.copy()
                self.assertEqual(c.read_file(TEST_PATH), TEST_BYTES)
                self.assertEqual(c.metadata, metadata)
                if flags & 1:
                    self.assertEqual(c.read_file("/bOoT/umi26.Txt"), TEST_BYTES)
                else:
                    with self.assertRaises(FileNotFoundError):
                        c.read_file(TEST_PATH.lower())
                self.assertEqual(c.source.getvalue(), raw)

    def test_path_restrictions(self):
        c = opened_image(file_image())
        for path in ("", "/", "BOOT/UMI26.TXT", "/BOOT/", "/BOOT//UMI26.TXT", "/./BOOT",
                     "/BOOT/../BOOT", "/BOOT/\0", "/\u00c4", "/" + "a"*256, "/a"*33,
                     ("/" + "a"*255)*5, "/BOOT", TEST_PATH + "/extra"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                c.read_file(path)
        for path in ("/UMI26.TXT", "/OTHER/UMI26.TXT", "/BOOT/OTHER.TXT"):
            with self.subTest(path=path), self.assertRaises(FileNotFoundError):
                c.read_file(path)
        with self.assertRaises(ValueError):
            c.read_file(TEST_PATH, slot=1)

    def test_nested_directory_and_damaged_keys(self):
        records = file_records(1, nested=True)
        c = opened_image(file_image(1, records))
        self.assertEqual(c.read_file("/efi/Boot/umi26.txt"), TEST_BYTES)
        with self.assertRaises(FileNotFoundError):
            c.read_file(TEST_PATH)
        key, value = records["boot"]
        for suffix in (b"B\0OT\0", b"BO/T\0", b"B\xc3\x84T\0", b"BOOT", b"BOOT!", b""):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                records["boot"] = key[:12] + suffix, value
                opened_image(file_image(1, records)).read_file("/EFI" + TEST_PATH)

    def test_bad_file_metadata_with_valid_object_checksums(self):
        for record, at, fmt, bad in [
            ("boot", 0, "Q", 2), ("boot", 16, "H", 8), ("directory", 80, "H", 0o100644),
            ("name", 0, "Q", 19), ("name", 16, "H", 10), ("file", 0, "Q", 2),
            ("file", 8, "Q", 21), ("file", 56, "I", 2), ("file", 68, "I", 0x20),
            ("file", 80, "H", 0o120777), ("file", 94, "H", 55), ("file", 96, "B", 8),
            ("file", 100, "B", 12), ("file", 102, "H", 41), ("file", 120, "Q", 0),
            ("file", 120, "Q", 2**20+1), ("file", 128, "Q", 4096), ("file", 136, "Q", 1),
            ("refs", 0, "I", 2), ("first", 0, "Q", 0), ("first", 0, "Q", 4095),
            ("first", 0, "Q", (1 << 56) | 4096), ("first", 8, "Q", 16),
            ("first", 8, "Q", 0), ("second", 8, "Q", 15), ("second", 8, "Q", 5),
            ("second", 8, "Q", 12), ("second", 16, "Q", 1),
        ]:
            with self.subTest(record=record, offset=at, value=bad):
                records = file_records()
                put(records[record][1], at, fmt, bad)
                c = opened_image(file_image(records=records))
                with self.assertRaises(ValueError):
                    c.read_file(TEST_PATH)

    def test_missing_or_malformed_records(self):
        for missing in ("directory", "file", "refs", "first", "second"):
            with self.subTest(missing=missing):
                records = file_records()
                del records[missing]
                with self.assertRaises(ValueError):
                    opened_image(file_image(records=records)).read_file(TEST_PATH)
        for record in ("name", "file", "second"):
            with self.subTest(truncated=record):
                records = file_records()
                records[record][1].pop()
                with self.assertRaises(ValueError):
                    opened_image(file_image(records=records)).read_file(TEST_PATH)
        records = file_records(1)
        key, value = records["name"]
        records["alias"] = key.replace(b"UMI26.TXT", b"umi26.txt"), value
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            opened_image(file_image(1, records)).read_file(TEST_PATH)
        for offset in (1, 8192):
            records = file_records()
            key, value = records["second"]
            records["second"] = key[:8] + struct.pack("<Q", offset), value
            with self.assertRaises(ValueError):
                opened_image(file_image(records=records)).read_file(TEST_PATH)

    def test_short_data_read_and_budget(self):
        raw = file_image()
        c = opened_image(raw)
        c.source.truncate(len(raw) - 1)
        with self.assertRaisesRegex(ValueError, "short block"):
            c.read_file(TEST_PATH)
        c = opened_image(raw)
        c.remaining = 4096
        with self.assertRaisesRegex(ValueError, "read limit"):
            c.read_file(TEST_PATH)

    def test_check_umi_cli(self):
        import json
        import subprocess
        import sys

        script = Path(__file__).resolve().parents[1] / "tools" / "inspect_apfs.py"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.raw"
            cmd = [sys.executable, script, path, "--check-umi"]
            raw = bytearray(file_image())
            path.write_bytes(raw)
            report = json.loads(subprocess.check_output(cmd, timeout=10))
            self.assertEqual(report["scope"], "verified-test-file")
            self.assertEqual((report["path"], report["file_bytes"]), (TEST_PATH, 5000))
            self.assertEqual(path.read_bytes(), raw)
            raw[13 * 4096 + 903] ^= 1  # last logical byte of the second extent
            path.write_bytes(raw)
            self.assertEqual(inspect_apfs(path)["scope"], "root-inode-metadata-only")
            result = subprocess.run(cmd, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"fixture bytes differ", result.stderr)
            self.assertFalse(result.stdout)
            self.assertEqual(path.read_bytes(), raw)
