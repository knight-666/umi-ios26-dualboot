/* Standalone tests for the same block decoder used in the guest. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "umi26_tree_blocks.h"

enum { TABLE = 4 * (UMI26_TREE_COUNT + 1) };
static uint8_t packed[UMI26_TREE_PACK_LIMIT + 1], output[4098], expected[4096];

static void put32(unsigned offset, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
        packed[offset + i] = (uint8_t)(value >> (8 * i));
}

/* Supply only the first stream to test token parsing without a disk. */
static int decode(unsigned periodic, const uint8_t *src, unsigned size)
{
    put32(0, TABLE | (periodic << 31));
    put32(4, TABLE + size);
    put32(TABLE - 4, TABLE + size);
    memcpy(packed + TABLE, src, size);
    memset(output, 0xa5, sizeof(output));
    int ok = umi26_tree_block(packed, TABLE + size, 0, output + 1);
    assert(output[0] == 0xa5 && output[4097] == 0xa5);
    return ok;
}

static void test_streams(void)
{
    /* One literal, overlapping short copy of three bytes, then 4092. */
    uint8_t copy[] = {0, 42, 128, 0, 255, 251, 0, 1};
    assert(decode(0, copy, sizeof(copy)));
    for (unsigned i = 1; i <= 4096; ++i) assert(output[i] == 42);
    for (unsigned i = 0; i < sizeof(copy); ++i) assert(!decode(0, copy, i));
    copy[5]++; /* overrun */
    assert(!decode(0, copy, sizeof(copy)));
    copy[5] -= 2; /* incomplete output */
    assert(!decode(0, copy, sizeof(copy)));
    copy[5]++;
    copy[7] = 0; /* zero distance */
    assert(!decode(0, copy, sizeof(copy)));
    copy[7] = 5; /* before start */
    assert(!decode(0, copy, sizeof(copy)));
    copy[7] = 1;
    copy[3] = 1;
    assert(!decode(0, copy, sizeof(copy)));

    uint8_t pattern[] = {5, 0, 'a', 'b'};
    assert(decode(1, pattern, sizeof(pattern)));
    assert(!memcmp(output + 1, "ababa", 5));
    for (unsigned i = 6; i <= 4096; ++i) assert(!output[i]);
    assert(!decode(1, pattern, 1));
    assert(!decode(1, pattern, 2));
    pattern[1] = 16;
    assert(!decode(1, pattern, sizeof(pattern)));
    pattern[0] = pattern[1] = 0;
    assert(!decode(1, pattern, sizeof(pattern)));
    assert(decode(1, pattern, 2));
    for (unsigned i = 1; i <= 4096; ++i) assert(!output[i]);

    assert(!umi26_tree_block(NULL, TABLE + 2, 0, output + 1));
    assert(!umi26_tree_block(packed, TABLE + 2, 0, NULL));
    assert(!umi26_tree_block(packed, TABLE + 2, 0, packed + TABLE + 1));
    assert(!umi26_tree_block(packed, TABLE + 2, UMI26_TREE_COUNT, output + 1));
    assert(!umi26_tree_block(packed, TABLE + 1, 0, output + 1));
    assert(!umi26_tree_block(packed, TABLE, 0, output + 1));
    assert(!umi26_tree_block(packed, sizeof(packed), 0, output + 1));
    put32(4, TABLE + 3);
    assert(!umi26_tree_block(packed, TABLE + 2, 0, output + 1));
    put32(4, TABLE - 1);
    assert(!umi26_tree_block(packed, TABLE + 2, 0, output + 1));
    put32(0, TABLE - 8);
    assert(!umi26_tree_block(packed, TABLE + 2, 0, output + 1));
}

int main(int argc, char **argv)
{
    test_streams();
    if (argc == 1) return 0;
    assert(argc == 3);
    FILE *input = fopen(argv[1], "rb"), *ref = fopen(argv[2], "rb");
    assert(input && ref);
    unsigned size = (unsigned)fread(packed, 1, sizeof(packed), input);
    assert(size <= UMI26_TREE_PACK_LIMIT && feof(input));
    fclose(input);
    for (unsigned lba = UMI26_TREE_COUNT; lba-- > 0;) {
        memset(output, 0xa5, sizeof(output));
        assert(umi26_tree_block(packed, size, lba, output + 1));
        assert(output[0] == 0xa5 && output[4097] == 0xa5);
        assert(!fseek(ref, lba * 4096L, SEEK_SET));
        assert(fread(expected, 1, sizeof(expected), ref) == sizeof(expected));
        assert(!memcmp(output + 1, expected, sizeof(expected)));
    }
    fclose(ref);
    return 0;
}
