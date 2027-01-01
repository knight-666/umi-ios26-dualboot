/* Host-only test. Supply the 4 MiB synthetic APFS image containing
 * /BOOT/UMI26.TXT. All faults are injected in RAM, never into the file. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../kernel/umi26_fat12.h"
#include "../kernel/umi26_apfs.h"
#ifdef NDEBUG
#error "This test requires assertions"
#endif

enum { BLOCKS = 1024, BLOCK = 4096, LENGTH = 5000 };
static uint8_t image[BLOCKS][BLOCK];
static struct umi26_apfs tree;
static unsigned calls, fail_at;
static const unsigned order[] = {
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 61, 62, 63, 64, 65, 66, 91, 92
};
enum { READS = sizeof(order) / sizeof(order[0]), METADATA = READS - 2 };

static int read_sector(unsigned block, uint8_t *out)
{
    assert(block < BLOCKS && calls < READS && block == order[calls] && out);
    if (++calls == fail_at) return 1;
    memcpy(out, image[block], BLOCK);
    return 0;
}

static void check_range(uint64_t offset, uint64_t want, unsigned expected)
{
    const uint8_t *src = image[0];
    unsigned n = 1;
    assert(!umi26_apfs_range(&tree, offset, want, &src, &n));
    assert(n == expected && (src != NULL) == (n != 0));
    for (unsigned i = 0; i < n; ++i)
        assert(src[i] == 'A' + (offset + i) % 26);
}

/* Replay the same successful path until the first error. In particular, a
 * failed second data block must not expose the first as a successful read. */
static int read_path(void)
{
    calls = 0;
    int rc = umi26_apfs_mount(&tree, read_sector);
    if (rc) {
        assert(!tree.sector);
        return rc;
    }
    unsigned node = 0;
    rc = umi26_apfs_lookup(&tree, UMI26_ROOT, "BOOT", 4, &node);
    if (!rc) {
        assert(node == UMI26_DIR);
        rc = umi26_apfs_lookup(&tree, node, "UMI26.TXT", 9, &node);
    }
    if (!rc) {
        assert(node == UMI26_FILE);
        assert(calls == METADATA);
        check_range(0, 0, 0);
        check_range(LENGTH, 1, 0);
        check_range(UINT64_MAX, UINT64_MAX, 0);
        assert(calls == METADATA);
        unsigned n = 1;
        const uint8_t *src = image[0];
        rc = umi26_apfs_range(&tree, 0, LENGTH, &src, &n);
        if (rc) {
            assert(!src && !n);
        } else {
            assert(calls == READS);
            assert(n == LENGTH && src);
            for (unsigned i = 0; i < n; ++i) assert(src[i] == 'A' + i % 26);
            check_range(BLOCK - 1, 3, 3);
            check_range(LENGTH - 1, UINT64_MAX, 1);
            check_range(0, UINT64_MAX, LENGTH);
            assert(calls == READS);
        }
    }
    umi26_apfs_unmount(&tree);
    assert(!tree.sector);
    return rc;
}

static void check_misses(void)
{
    calls = 0;
    unsigned node = 99, n = 1;
    const uint8_t *src = image[0];
    assert(umi26_apfs_mount(NULL, read_sector) == 10);
    assert(umi26_apfs_mount(&tree, NULL) == 10);
    assert(!umi26_apfs_mount(&tree, read_sector));
    assert(umi26_apfs_mount(&tree, read_sector) == 10);
    assert(umi26_apfs_lookup(&tree, UMI26_ROOT, "UMI26.TXT", 9, &node) == 16 && !node);
    assert(umi26_apfs_lookup(&tree, UMI26_ROOT, "boot", 4, &node) == 16 && !node);
    assert(umi26_apfs_lookup(&tree, UMI26_ROOT, "BOOT", 256, &node) == 10 && !node);
    assert(!umi26_apfs_lookup(&tree, UMI26_ROOT, "BOOT", 4, &node) && node == UMI26_DIR);
    assert(umi26_apfs_lookup(&tree, node, "MISSING.TXT", 11, &node) == 16 && !node);
    assert(umi26_apfs_range(&tree, 0, 1, &src, &n) == 10 && !src && !n);
    umi26_apfs_unmount(&tree);
    assert(umi26_apfs_lookup(&tree, UMI26_ROOT, "BOOT", 4, &node) == 10 && !node);
    assert(umi26_apfs_range(&tree, 0, 1, &src, &n) == 10 && !src && !n);
    assert(calls == METADATA);
}

/* Build a test object's Fletcher-64 checksum independently, reducing after
 * each word. This exercises record validation beyond checksum rejection. */
static void put32(uint8_t *p, uint32_t word)
{
    for (unsigned i = 0; i < 4; ++i) p[i] = (uint8_t)(word >> (8 * i));
}

static void update_checksum(uint8_t *b)
{
    uint64_t a = 0, sum = 0;
    for (unsigned i = 8; i < BLOCK; i += 4) {
        uint32_t word = 0;
        for (unsigned j = 4; j; --j) word = (word << 8) | b[i + j - 1];
        a = (a + word) % UINT32_MAX;
        sum = (sum + a) % UINT32_MAX;
    }
    put32(b, UINT32_MAX - (a + sum) % UINT32_MAX);
    put32(b + 4, sum ? sum : UINT32_MAX);
}

static unsigned check_fields(void)
{
    /* Offsets within the two one-item maps and ten-record leaf of this
     * fixture. The extent value begins at 3464, its block address at 3472. */
    static const struct { unsigned block, offset, value; } cases[] = {
        {61, 52, 1},     /* object-map address above 32 bits */
        {62, 4048, 0},   /* volume pointer into block zero */
        {63, 56, 0x28},  /* unsupported volume feature */
        {63, 264, 0},    /* volume is not marked plaintext */
        {65, 4048, 91},  /* tree pointer into file data */
        {66, 36, 11},    /* record count */
        {66, 56, 1},     /* first key offset */
        {66, 266, 2},    /* file placed under the wrong parent */
        {66, 3612, 4096}, /* inode size */
        {66, 3464, 4096}, /* extent too short */
        {66, 3472, 66},  /* extent aliases filesystem metadata */
        {66, 3472, 1023}, /* extent goes off the end */
        {66, 3476, 1},   /* extent address above 32 bits */
    };
    unsigned count = sizeof(cases) / sizeof(cases[0]);
    for (unsigned i = 0; i < count; ++i) {
        uint8_t saved[BLOCK], *b = image[cases[i].block];
        memcpy(saved, b, BLOCK);
        update_checksum(b);
        assert(!memcmp(b, saved, BLOCK));
        put32(b + cases[i].offset, cases[i].value);
        update_checksum(b);
        assert(read_path() == 14 && calls && order[calls - 1] == cases[i].block);
        memcpy(b, saved, BLOCK);
    }
    return count;
}

static int read_alternate(unsigned block, uint8_t *out)
{
    /* INIT comes first by directory hash. ALPHA comes first by inode ID. */
    unsigned target[] = {92, 93, 91, 92, 93};
    assert(block < BLOCKS && calls < METADATA + 5);
    assert(block == (calls < METADATA ? order[calls] : target[calls - METADATA]));
    ++calls;
    memcpy(out, image[block], BLOCK);
    return 0;
}

static void alternate(void)
{
    unsigned node = 0;
    calls = 0;
    assert(!umi26_apfs_mount(&tree, read_alternate));
    assert(umi26_apfs_lookup(&tree, UMI26_ROOT, "BOOT", 4, &node) == 16);
    assert(!umi26_apfs_lookup(&tree, UMI26_ROOT, "SYS", 3, &node) && node == UMI26_DIR);
    assert(umi26_apfs_lookup(&tree, UMI26_DIR, "UMI26.TXT", 9, &node) == 16);
    assert(!umi26_apfs_lookup(&tree, UMI26_DIR, "INIT", 4, &node) && node == UMI26_FILE);
    check_range(0, UINT64_MAX, LENGTH);
    assert(!umi26_apfs_lookup(&tree, UMI26_DIR, "ALPHA.TXT", 9, &node) && node == UMI26_FILE);
    const uint8_t *p;
    unsigned size;
    assert(!umi26_apfs_range(&tree, 0, UINT64_MAX, &p, &size) && size == BLOCK);
    for (unsigned i = 0; i < size; ++i) assert(p[i] == 'X');
    check_range(BLOCK, 1, 0);
    assert(!umi26_apfs_lookup(&tree, UMI26_DIR, "INIT", 4, &node));
    check_range(BLOCK - 1, 3, 3);
    assert(calls == METADATA + 5);
    umi26_apfs_unmount(&tree);
    puts("APFS: alternate directory, two sibling files, cache invalidation passed");
}

int main(int argc, char **argv)
{
    if (argc != 2 && !(argc == 3 && !strcmp(argv[2], "--alternate"))) return 2;
    FILE *fp = fopen(argv[1], "rb");
    if (!fp) return 2;
    int exact = fread(image, 1, sizeof(image), fp) == sizeof(image) &&
                fgetc(fp) == EOF && !ferror(fp);
    if (fclose(fp) || !exact) return 2;
    if (argc == 3) {
        alternate();
        return 0;
    }

    assert(!read_path() && calls == READS);
    check_misses();
    for (fail_at = 1; fail_at <= READS; ++fail_at) {
        assert(read_path() == 11 && calls == fail_at);
    }
    fail_at = 0;

    /* Change a checksum byte on each object or dirty an unused descriptor
     * slot. Raw file data blocks have no object header. */
    for (unsigned i = 0; i < METADATA; ++i) {
        uint8_t *b = image[order[i]];
        b[0] ^= 1;
        assert(read_path() == 14 && calls == i + 1);
        b[0] ^= 1;
    }
    unsigned fields = check_fields();
    assert(!read_path() && calls == READS);
    printf("APFS: %u bytes, %u I/O failures, %u damaged blocks, %u malformed fields passed\n",
           LENGTH, READS, METADATA, fields);
    return 0;
}
