#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../kernel/umi26_fat12.h"

static uint8_t disk[16 * UMI26_FAT_SECTOR];
static struct umi26_fat fs;
static unsigned calls, broken;
static unsigned order[] = {0, 1, 2, 3, 15, 4, 7};

static int read_one(unsigned lba, uint8_t *dst)
{
    assert(calls < sizeof(order) / sizeof(order[0]) && lba == order[calls]);
    if (++calls == broken) return 1;
    memcpy(dst, disk + lba * UMI26_FAT_SECTOR, UMI26_FAT_SECTOR);
    return 0;
}

static void lookup(unsigned parent, const char *s, int code, unsigned expected)
{
    unsigned node = 99;
    assert(umi26_fat_lookup(&fs, parent, s, strlen(s), &node) == code);
    assert(node == expected);
}

static void check_range(uint64_t off, uint64_t want, int code, unsigned expected)
{
    const uint8_t *bytes = disk;
    unsigned length = 1;
    assert(umi26_fat_range(&fs, off, want, &bytes, &length) == code);
    assert(length == expected && (bytes != NULL) == (length != 0));
    for (unsigned i = 0; i < length; ++i) assert(bytes[i] == 'A' + (off + i) % 26);
}

static void check(int code, unsigned requests)
{
    calls = 0;
    int status = umi26_fat_mount(&fs, read_one);
    if (status) {
        assert(status == code && !fs.sector);
    } else {
        unsigned node;
        status = umi26_fat_lookup(&fs, UMI26_ROOT, "BOOT", 4, &node);
        if (!status) {
            assert(node == UMI26_DIR);
            status = umi26_fat_lookup(&fs, node, "UMI26.TXT", 9, &node);
        }
        if (!status) {
            assert(node == UMI26_FILE);
            check_range(0, UMI26_FAT_LENGTH, code, code ? 0 : UMI26_FAT_LENGTH);
        } else {
            assert(status == code && !node);
            check_range(0, 1, 10, 0);
        }
        umi26_fat_unmount(&fs);
    }
    assert(calls == requests);
    lookup(UMI26_ROOT, "BOOT", 10, 0);
    check_range(0, 1, 10, 0);
}

static void test_paths(void)
{
    calls = 0;
    assert(umi26_fat_mount(NULL, read_one) == 10 && umi26_fat_mount(&fs, NULL) == 10);
    assert(!umi26_fat_mount(&fs, read_one));
    assert(umi26_fat_mount(&fs, read_one) == 10);
    lookup(UMI26_ROOT, "UMI26.TXT", 16, 0);
    lookup(UMI26_DIR, "UMI26.TXT", 10, 0);
    const char *bad[] = {"", ".", "..", ".TXT", "A.", "A..B", "A/B", "A\\B", "A B",
                         "A:B", "NINEBYTES", "LONG.NAME", "12345678.1234"};
    for (unsigned i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i)
        lookup(UMI26_ROOT, bad[i], 10, 0);
    unsigned node;
    assert(umi26_fat_lookup(&fs, UMI26_ROOT, "BOOT\0A", 6, &node) == 10 && !node);
    assert(umi26_fat_lookup(&fs, UMI26_ROOT, NULL, 1, &node) == 10 && !node);
    assert(umi26_fat_lookup(&fs, UMI26_ROOT, "BOOT", 4, NULL) == 10);
    assert(calls == 4);
    lookup(UMI26_ROOT, "BoOt", 0, UMI26_DIR);
    lookup(UMI26_ROOT, "BOOT", 0, UMI26_DIR);
    lookup(UMI26_DIR, "BOOT", 16, 0);
    lookup(UMI26_DIR, "UMI26.BIN", 16, 0);
    check_range(0, 1, 10, 0);
    lookup(UMI26_DIR, "umi26.tXt", 0, UMI26_FILE);
    lookup(UMI26_FILE, "UMI26.TXT", 10, 0);
    check_range(0, 0, 0, 0);
    check_range(5000, 1, 0, 0);
    check_range(UINT64_MAX, UINT64_MAX, 0, 0);
    assert(calls == 5);
    check_range(4095, 3, 0, 3);
    check_range(4999, UINT64_MAX, 0, 1);
    check_range(0, UINT64_MAX, 0, 5000);
    assert(calls == 7);
    umi26_fat_unmount(&fs);
    lookup(UMI26_DIR, "UMI26.TXT", 10, 0);
    check_range(4095, 3, 10, 0);

    /* Reusing the mount must observe names and content from the new disk. */
    calls = 0;
    memcpy(disk + 3 * UMI26_FAT_SECTOR, "SYS_1      ", 11);
    memcpy(disk + 15 * UMI26_FAT_SECTOR + 64, "12345678BIN", 11);
    disk[4 * UMI26_FAT_SECTOR] = 'Z';
    assert(!umi26_fat_mount(&fs, read_one));
    lookup(UMI26_ROOT, "BOOT", 16, 0);
    lookup(UMI26_ROOT, "sys_1", 0, UMI26_DIR);
    lookup(UMI26_DIR, "UMI26.TXT", 16, 0);
    lookup(UMI26_DIR, "12345678.bin", 0, UMI26_FILE);
    unsigned length;
    const uint8_t *bytes;
    assert(!umi26_fat_range(&fs, 0, 1, &bytes, &length));
    assert(length == 1 && bytes[0] == 'Z' && calls == 7);
    umi26_fat_unmount(&fs);
    umi26_fat_seed(disk, 2);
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
            unsigned dir = 13;
            while (dir == a || dir == b) --dir;
            uint8_t entries[96];
            memcpy(entries, disk + 15 * UMI26_FAT_SECTOR, sizeof(entries));
            entries[26] = dir;
            entries[64 + 26] = a;
            memset(disk + 4 * UMI26_FAT_SECTOR, 0, 12 * UMI26_FAT_SECTOR);
            disk[3 * UMI26_FAT_SECTOR + 26] = dir;
            memcpy(disk + (dir + 2) * UMI26_FAT_SECTOR, entries, sizeof(entries));
            place(2, 0);
            place(5, 0);
            place(13, 0);
            place(dir, 0xfff);
            place(a, b);
            place(b, 0xff8);
            order[4] = dir + 2;
            order[5] = a + 2;
            order[6] = b + 2;
            for (unsigned i = 0; i < UMI26_FAT_LENGTH; ++i)
                disk[order[5 + i / UMI26_FAT_SECTOR] * UMI26_FAT_SECTOR + i % UMI26_FAT_SECTOR] =
                    'A' + i % 26;
            check(0, 7);
            place(b, a);
            check(9, 5);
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
    test_paths();
    check(0, 7);
    for (broken = 1; broken <= 7; ++broken) check(11, broken);
    broken = 0;
    const unsigned bad_bpb[] = {11, 12, 13, 14, 16, 17, 19, 21, 22, 28, 32, 510, 511};
    for (unsigned i = 0; i < sizeof(bad_bpb) / sizeof(bad_bpb[0]); ++i) {
        disk[bad_bpb[i]] ^= 1;
        check(12, 1);
        disk[bad_bpb[i]] ^= 1;
    }
    const unsigned bad_root[] = {11, 20, 28, 30, 32};
    for (unsigned i = 0; i < sizeof(bad_root) / sizeof(bad_root[0]); ++i) {
        unsigned pos = 3 * UMI26_FAT_SECTOR + bad_root[i];
        disk[pos] ^= 1;
        check(14, 4);
        disk[pos] ^= 1;
    }
    const unsigned bad_dir[] = {0, 10, 11, 20, 26, 32, 43, 52, 58, 75, 84, 92, 94, 96};
    for (unsigned i = 0; i < sizeof(bad_dir) / sizeof(bad_dir[0]); ++i) {
        unsigned pos = 15 * UMI26_FAT_SECTOR + bad_dir[i];
        disk[pos] ^= 1;
        check(14, 5);
        disk[pos] ^= 1;
    }
    place(13, 13);
    check(15, 4);
    place(13, 0xfff);
    disk[15 * UMI26_FAT_SECTOR + 64 + 26] = 13;
    check(15, 5);
    for (unsigned mode = 8; mode <= 9; ++mode) {
        umi26_fat_seed(disk, mode);
        check(mode, mode == 8 ? 3 : 5);
    }
    /* Invalid, free, out-of-range, bad and reserved next clusters. */
    const unsigned links[] = {0, 1, 13, 14, 0xff0, 0xff7, 0xfff};
    for (unsigned i = 0; i < sizeof(links) / sizeof(links[0]); ++i) {
        umi26_fat_seed(disk, 2);
        for (unsigned copy = 1; copy <= 2; ++copy) {
            disk[copy * UMI26_FAT_SECTOR + 3] = (uint8_t)links[i];
            disk[copy * UMI26_FAT_SECTOR + 4] = (uint8_t)(links[i] >> 8);
        }
        check(15, 5);
    }
    umi26_fat_seed(disk, 2);
    check(0, 7);
    test_placements();
    return 0;
}
