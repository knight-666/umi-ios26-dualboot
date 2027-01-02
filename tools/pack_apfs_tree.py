"""Pack the pinned three-level APFS test disk for random block reads in QEMU."""
from collections import deque
import hashlib
import struct

TREE_SHA256 = "3d10f887c224e1d397707ae3a13b814e1cc91e0268ca71fdfe09f474a910db81"
BLOCKS = 4522
BLOCK_SIZE = 4096
PACK_LIMIT = 250 * 1024
PERIODIC = 1 << 31


def _metadata(block):
    """Group each byte lane of 32-bit words, then match within this block only."""
    data = b"".join(block[j::4] for j in range(4))
    out = bytearray()
    history = {}

    def literals(start, end):
        for off in range(start, end, 128):
            chunk = data[off:min(off + 128, end)]
            out.append(len(chunk) - 1)
            out.extend(chunk)

    pos = first = 0
    while pos + 3 <= BLOCK_SIZE:
        best, distance = 2, 0
        for prev in reversed(history.get(data[pos:pos + 3], ())):
            if pos + best >= BLOCK_SIZE or data[prev + best] != data[pos + best]:
                continue
            n = 3
            while pos + n < BLOCK_SIZE and data[prev + n] == data[pos + n]:
                n += 1
            if n > best and (pos - prev <= 2048 or n > 4):
                best, distance = n, pos - prev
                if n >= 128:
                    break
        if distance:
            literals(first, pos)
            if distance <= 2048 and best <= 16:
                out.extend(struct.pack(">H", 0x8000 | (best - 3) << 11 | (distance - 1)))
            else:
                out.extend(struct.pack(">HH", 0xf000 | (best - 1), distance))
            end = first = pos + best
        else:
            end = pos + 1
        # Keep both the search depth and the work per long match bounded.
        for j in range(max(pos, end - 128), end):
            history.setdefault(data[j:j + 3], deque(maxlen=12)).append(j)
        pos = end
    literals(first, BLOCK_SIZE)
    return bytes(out)


def pack_tree(data: bytes) -> bytes:
    """A little-endian offset per block and an end sentinel, then independent streams."""
    if (not isinstance(data, bytes) or len(data) != BLOCK_SIZE * BLOCKS or
            hashlib.sha256(data).hexdigest() != TREE_SHA256):
        raise ValueError("expected the exact generated three-level APFS test image")
    out = bytearray(4 * (BLOCKS + 1))
    for lba in range(BLOCKS):
        block = data[lba * BLOCK_SIZE:(lba + 1) * BLOCK_SIZE]
        # For a repeating prefix followed by zero padding, store just its
        # length and the original period. No knowledge of test filenames.
        body = block.rstrip(b"\x00")
        period = next((p for p in range(1, min(128, len(body)) + 1)
                       if body[p:] == body[:-p]), 0)
        if period or not body:
            struct.pack_into("<I", out, 4 * lba, len(out) | PERIODIC)
            out.extend(struct.pack("<H", len(body)))
            out.extend(body[:period])
        else:
            struct.pack_into("<I", out, 4 * lba, len(out))
            out.extend(_metadata(block))
        if len(out) > PACK_LIMIT:
            raise ValueError("packed APFS tree exceeds the virtual disk budget")
    struct.pack_into("<I", out, 4 * BLOCKS, len(out))
    return bytes(out)
