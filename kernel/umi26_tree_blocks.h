/* Independent 4 KiB reads from the host's pinned QEMU fixture.
 * The packed bytes and caller-owned output block must not overlap.
 * Discard the output on failure. APFS still verifies its own metadata. */
#ifndef UMI26_TREE_BLOCKS_H
#define UMI26_TREE_BLOCKS_H
#include <stdint.h>
#define UMI26_TREE_COUNT 4522u
#define UMI26_TREE_PACK_LIMIT (250u * 1024u)

static uint32_t umi26_pack_index(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Inverse of the packer's byte lanes, without a second 4 KiB buffer. */
static unsigned umi26_pack_lane(unsigned i)
{
    return 4u * (i % 1024u) + i / 1024u;
}

static int umi26_tree_block(const uint8_t *packed, unsigned packed_size,
                            unsigned lba, uint8_t *dst)
{
    const unsigned table = 4u * (UMI26_TREE_COUNT + 1u);
    uintptr_t src = (uintptr_t)packed, out = (uintptr_t)dst;
    if (!packed || !dst || lba >= UMI26_TREE_COUNT ||
        packed_size <= table || packed_size > UMI26_TREE_PACK_LIMIT ||
        src > UINTPTR_MAX - packed_size || out > UINTPTR_MAX - 4096u ||
        (out < src + packed_size && src < out + 4096u)) return 0;
    if ((umi26_pack_index(packed) & 0x7fffffffu) != table ||
        umi26_pack_index(packed + table - 4) != packed_size) return 0;
    uint32_t entry = umi26_pack_index(packed + lba * 4);
    unsigned pos = entry & 0x7fffffffu;
    unsigned end = umi26_pack_index(packed + (lba + 1) * 4) & 0x7fffffffu;
    if (pos < table || pos >= end || end > packed_size) return 0;

    if (entry >> 31) {
        /* Repeat the saved pattern up to the unpadded byte count. */
        if (end - pos < 2) return 0;
        unsigned n = packed[pos] | ((unsigned)packed[pos + 1] << 8);
        pos += 2;
        unsigned period = end - pos;
        if (n > 4096 || period > 128 || period > n || (n && !period)) return 0;
        for (unsigned i = 0; i < n; ++i) dst[i] = packed[pos + i % period];
        for (unsigned i = n; i < 4096; ++i) dst[i] = 0;
        return 1;
    }

    unsigned used = 0;
    while (pos < end) {
        unsigned tag = packed[pos++], n, distance;
        if (tag < 128) {
            n = tag + 1;
            if (n > end - pos || n > 4096 - used) return 0;
            for (unsigned i = 0; i < n; ++i)
                dst[umi26_pack_lane(used++)] = packed[pos++];
            continue;
        }
        if (tag < 240) {
            /* 1 flag bit, 4 length bits, 11 distance bits. */
            if (pos == end) return 0;
            n = 3 + ((tag - 128) >> 3);
            distance = 1 + ((tag & 7) << 8) + packed[pos++];
        } else {
            /* 4 flag bits, 12 length bits, 16 distance bits. */
            if (end - pos < 3) return 0;
            n = 1 + ((tag & 15) << 8) + packed[pos++];
            distance = ((unsigned)packed[pos] << 8) | packed[pos + 1];
            pos += 2;
            if (n < 5) return 0;
        }
        if (!distance || distance > used || n > 4096 - used) return 0;
        for (unsigned i = 0; i < n; ++i, ++used)
            dst[umi26_pack_lane(used)] = dst[umi26_pack_lane(used - distance)];
    }
    return used == 4096;
}
#endif
