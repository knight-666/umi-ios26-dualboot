/* Host conformance test for the exact same APFS walk used in the VM. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define UMI26_LARGE_TREE 1
#include "umi26_apfs.h"

static struct umi26_apfs fs;
static uint8_t disk[4522][4096];
static unsigned reads, bad, fault, offset;

static void checksum(uint8_t *p)
{
    uint64_t a = 0, b = 0, m = 0xffffffffU;
    for (unsigned i = 8; i < 4096; i += 4) {
        a += umi26_ap32(p + i);
        b += a;
    }
    uint64_t lo = m - (a + b) % m;
    uint64_t word = lo | ((m - (a + lo) % m) << 32);
    for (unsigned i = 0; i < 8; ++i) p[i] = (uint8_t)(word >> (8 * i));
}

static int read_sector(unsigned n, uint8_t *p)
{
    assert(n < 4522);
    ++reads;
    if (fault == 1 && n == bad) return 1;
    memcpy(p, disk[n], 4096);
    if (n == bad && fault >= 2) {
        p[offset] ^= 1;
        if (fault == 3) checksum(p);
    }
    return 0;
}

static void reject(unsigned at, unsigned byte, unsigned mode)
{
    bad = at;
    offset = byte;
    fault = mode;
    reads = 0;
    assert(umi26_tree_mount(&fs, read_sector) == (mode == 1 ? 11 : 14));
    assert(!fs.sector && reads && reads <= 175);
    unsigned id = 99;
    assert(umi26_tree_lookup(&fs, 2, "D00", 3, &id) == 10 && !id);
}

static unsigned lookup(unsigned parent, const char *s)
{
    unsigned id;
    assert(!umi26_tree_lookup(&fs, parent, s, (unsigned)strlen(s), &id));
    return id;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    FILE *in = fopen(argv[1], "rb");
    assert(in && fread(disk, 1, sizeof(disk), in) == sizeof(disk));
    assert(fgetc(in) == EOF);
    fclose(in);
    for (unsigned i = 0; i < 175; ++i) {
        unsigned at = i < 13 ? i : i + 48;
        reject(at, 0, 1);
        reject(at, 123, 2);
    }
    /* Valid checksums, malformed entries: map separators, child references,
     * table offsets, record lengths, directory type, stream and extent. */
    const unsigned invalid[][2] = {
        {65,632}, {65,4048}, {66,4088}, {67,4072}, {68,34}, {68,4080},
        {68,4088}, {68,4048}, {69,56}, {69,4088}, {70,120}, {71,696},
        {71,4094}, {72,58}, {222,3936}, {222,3932}, {222,3908}
    };
    for (unsigned i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i)
        reject(invalid[i][0], invalid[i][1], 3);
    fault = reads = 0;
    assert(!umi26_tree_mount(&fs, read_sector) && reads == 175);
    assert(fs.catalog.files == 2000 && fs.catalog.pending == 155 && fs.catalog.records == 8084);
    assert(umi26_tree_mount(&fs, read_sector) == 10);
    unsigned first = 0, second = 0;
    for (unsigned n = 0; n < 2000; ++n) {
        char dir[12], file[16], line[16];
        snprintf(dir, sizeof(dir), "D%02u", n / 100);
        snprintf(file, sizeof(file), "F%04u.TXT", n);
        snprintf(line, sizeof(line), "file %04u\n", n);
        unsigned id = lookup(lookup(lookup(2, dir), "DATA"), file);
        if (!n) first = id;
        if (n == 1) second = id;
        const uint8_t *p;
        unsigned len;
        assert(!umi26_tree_range(&fs, id, 0, UINT64_MAX, &p, &len) && len == 4500);
        for (unsigned i = 0; i < len; ++i) assert(p[i] == (uint8_t)line[i % 10]);
        assert(!umi26_tree_range(&fs, id, 4090, 426, &p, &len) && len == 410);
        assert(!umi26_tree_range(&fs, id, 4500, 1, &p, &len) && !len && !p);
    }
    assert(reads == 4175);
    unsigned id;
    assert(umi26_tree_lookup(&fs, lookup(lookup(2, "D00"), "DATA"), "F1999.TXT", 9, &id) == 16);
    assert(umi26_tree_lookup(&fs, first, "DATA", 4, &id) == 10);
    const uint8_t *p;
    unsigned len;
    assert(umi26_tree_range(&fs, 2, 0, 1, &p, &len) == 10);
    assert(!umi26_tree_range(&fs, first, 0, 10, &p, &len));
    fault = 1;
    bad = 269;
    assert(umi26_tree_range(&fs, second, 0, 10, &p, &len) == 11 && !p && !len && !fs.loaded);
    assert(!umi26_tree_range(&fs, first, 0, 10, &p, &len));
    assert(!memcmp(p, "file 0000\n", 10));
    return 0;
}
