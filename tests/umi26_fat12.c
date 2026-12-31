#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../kernel/umi26_fat12.h"

static uint8_t disk[16 * UMI26_FAT_SECTOR], data[UMI26_FAT_LENGTH + 2];
static unsigned calls, broken;
static unsigned order[] = {0, 1, 2, 3, 4, 7};

static int read_one(unsigned lba, uint8_t *dst)
{
    assert(calls < 6 && lba == order[calls]);
    if (++calls == broken) return 1;
    memcpy(dst, disk + lba * UMI26_FAT_SECTOR, UMI26_FAT_SECTOR);
    return 0;
}

static void check(unsigned capacity, int code, unsigned requests)
{
    memset(data, 0xa5, sizeof(data));
    calls = 0;
    unsigned length = 1;
    assert(umi26_fat_read(read_one, data + 1, capacity, &length) == code);
    assert(calls == requests && length == (code ? 0u : UMI26_FAT_LENGTH));
    for (unsigned i = 0; i < sizeof(data); ++i) {
        unsigned expected = i && i <= length ? 'A' + (i - 1) % 26 : 0xa5;
        assert(data[i] == expected);
    }
}

/* Independent FAT12 writer for every two-cluster placement. */
static void place(unsigned cluster, unsigned value)
{
    for (unsigned f = 1; f <= 2; ++f) {
        uint8_t *entry = disk + f * UMI26_FAT_SECTOR + cluster * 3 / 2;
        if (cluster & 1) {
            entry[0] = (entry[0] & 15) | ((value & 15) << 4);
            entry[1] = value >> 4;
        } else {
            entry[0] = value & 255;
            entry[1] = (entry[1] & 240) | (value >> 8);
        }
    }
}

static void test_placements(void)
{
    for (unsigned a = 2; a <= 13; ++a) {
        for (unsigned b = 2; b <= 13; ++b) {
            if (a == b) continue;
            umi26_fat_seed(disk, 2);
            memset(disk + 4 * UMI26_FAT_SECTOR, 0, 12 * UMI26_FAT_SECTOR);
            disk[3 * UMI26_FAT_SECTOR + 26] = a;
            place(2, 0);
            place(5, 0);
            place(a, b);
            place(b, 0xff8);
            order[4] = a + 2;
            order[5] = b + 2;
            for (unsigned i = 0; i < UMI26_FAT_LENGTH; ++i)
                disk[order[4 + i / UMI26_FAT_SECTOR] * UMI26_FAT_SECTOR + i % UMI26_FAT_SECTOR] =
                    'A' + i % 26;
            check(5000, 0, 6);
            place(b, a);
            check(5000, 9, 4);
        }
    }
}

int main(int argc, char **argv)
{
    umi26_fat_seed(disk, 2);
    if (argc == 2) {
        FILE *fp = fopen(argv[1], "wb");
        assert(fp && fwrite(disk, 1, sizeof(disk), fp) == sizeof(disk));
        assert(!fclose(fp));
        return 0;
    }
    unsigned length = 77;
    assert(umi26_fat_read(NULL, data, sizeof(data), &length) && !length);
    assert(umi26_fat_read(read_one, NULL, sizeof(data), &length));
    assert(umi26_fat_read(read_one, data, sizeof(data), NULL));
    check(4999, 10, 0);
    check(5000, 0, 6);
    for (broken = 1; broken <= 6; ++broken) check(5000, 11, broken);
    broken = 0;
    const unsigned bad_bpb[] = {11, 12, 13, 14, 16, 17, 19, 21, 22, 28, 32, 510, 511};
    for (unsigned i = 0; i < sizeof(bad_bpb) / sizeof(bad_bpb[0]); ++i) {
        disk[bad_bpb[i]] ^= 1;
        check(5000, 12, 1);
        disk[bad_bpb[i]] ^= 1;
    }
    const unsigned bad_root[] = {0, 10, 11, 20, 28, 30, 32};
    for (unsigned i = 0; i < sizeof(bad_root) / sizeof(bad_root[0]); ++i) {
        unsigned pos = 3 * UMI26_FAT_SECTOR + bad_root[i];
        disk[pos] ^= 1;
        check(5000, 14, 4);
        disk[pos] ^= 1;
    }
    for (unsigned mode = 8; mode <= 9; ++mode) {
        umi26_fat_seed(disk, mode);
        check(5000, mode, mode == 8 ? 3 : 4);
    }
    /* Invalid, free, out-of-range, bad and reserved next clusters. */
    const unsigned links[] = {0, 1, 14, 0xff0, 0xff7, 0xfff};
    for (unsigned i = 0; i < sizeof(links) / sizeof(links[0]); ++i) {
        umi26_fat_seed(disk, 2);
        for (unsigned copy = 1; copy <= 2; ++copy) {
            disk[copy * UMI26_FAT_SECTOR + 3] = (uint8_t)links[i];
            disk[copy * UMI26_FAT_SECTOR + 4] = (uint8_t)(links[i] >> 8);
        }
        check(5000, 15, 4);
    }
    umi26_fat_seed(disk, 2);
    check(5000, 0, 6);
    test_placements();
    return 0;
}
