/* Single-file FAT12 fixture for the paired, synchronous XNU test.
 * Accept only our 16-sector layout. No boot code, disk writes or allocation. */
#ifndef UMI26_FAT12_H
#define UMI26_FAT12_H
#include <stdint.h>

enum { UMI26_FAT_SECTOR = 4096, UMI26_FAT_LENGTH = 5000 };
enum { UMI26_ROOT = 1, UMI26_DIR, UMI26_FILE };
static const uint8_t umi26_fat_name[] = "UMI26   TXT";

static void umi26_fat_seed(uint8_t *media, unsigned mode)
{
    /* One reserved sector, two single-sector FATs, one root directory
     * sector (128 entries) and twelve one-sector clusters. */
    for (unsigned i = 0; i < 16 * UMI26_FAT_SECTOR; ++i) media[i] = 0;
    media[0] = 0xeb;
    media[1] = 0x3c;
    media[2] = 0x90;
    for (unsigned i = 0; i < 8; ++i) media[3 + i] = "UMI26   "[i];
    media[12] = 0x10;
    media[13] = 1;
    media[14] = 1;
    media[16] = 2;
    media[17] = 128;
    media[19] = 16;
    media[21] = 0xf8;
    media[22] = 1;
    media[24] = 16;
    media[26] = 1;
    media[36] = 0x80;
    media[38] = 0x29;
    media[39] = 0x26;
    for (unsigned i = 0; i < 11; ++i) media[43 + i] = "NO NAME    "[i];
    for (unsigned i = 0; i < 8; ++i) media[54 + i] = "FAT12   "[i];
    media[510] = 0x55;
    media[511] = 0xaa;
    for (unsigned copy = 1; copy <= 2; ++copy) {
        uint8_t *fat = media + copy * UMI26_FAT_SECTOR;
        fat[0] = 0xf8;
        fat[1] = fat[2] = 0xff;
        fat[3] = mode == 9 ? 2 : 5;
        if (mode == 8 && copy == 2) fat[3] ^= 1;
        fat[7] = 0xf0;
        fat[8] = 0xff;
        fat[19] = 0xf0; /* cluster 13 contains the BOOT directory */
        fat[20] = 0xff;
    }
    uint8_t *root = media + 3 * UMI26_FAT_SECTOR;
    uint8_t *dir = media + 15 * UMI26_FAT_SECTOR;
    for (unsigned i = 0; i < 11; ++i) {
        root[i] = "BOOT       "[i];
        dir[i] = ".          "[i];
        dir[32 + i] = "..         "[i];
        dir[64 + i] = umi26_fat_name[i];
    }
    root[11] = dir[11] = dir[43] = 0x10;
    root[26] = dir[26] = 13;
    root = dir + 64;
    root[11] = 0x20;
    root[24] = 0x21;
    root[25] = 0x5c;
    root[26] = 2;
    root[28] = UMI26_FAT_LENGTH & 255;
    root[29] = UMI26_FAT_LENGTH >> 8;
    for (unsigned i = 0; i < UMI26_FAT_LENGTH; ++i) {
        unsigned lba = i < UMI26_FAT_SECTOR ? 4 : 7;
        media[lba * UMI26_FAT_SECTOR + i % UMI26_FAT_SECTOR] = (uint8_t)('A' + i % 26);
    }
}

static unsigned umi26_fat_u16(const uint8_t *p)
{
    return (unsigned)p[0] | ((unsigned)p[1] << 8);
}

static unsigned umi26_fat_link(const uint8_t *fat, unsigned cluster)
{
    /* Called only with a checked cluster number from 2 through 13. */
    unsigned pair = umi26_fat_u16(fat + cluster + cluster / 2);
    return cluster & 1 ? pair >> 4 : pair & 0xfff;
}

/* One immutable two-level tree. No disk locations come from the path.
 * Metadata is cached per mount, payload is staged only on first read. */
struct umi26_fat {
    int (*sector)(unsigned, uint8_t *);
    unsigned dir, first, next, loaded;
    uint8_t fat[UMI26_FAT_SECTOR], root[UMI26_FAT_SECTOR], entries[UMI26_FAT_SECTOR];
    uint8_t bytes[2 * UMI26_FAT_SECTOR];
};

static int umi26_fat_mount(struct umi26_fat *fs, int (*read_sector)(unsigned, uint8_t *))
{
    if (!fs || !read_sector || fs->sector) return 10;
    uint8_t *a = fs->fat, *b = fs->root;
    if (read_sector(0, a)) return 11;
    if (a[510] != 0x55 || a[511] != 0xaa || umi26_fat_u16(a + 11) != UMI26_FAT_SECTOR ||
        a[13] != 1 || umi26_fat_u16(a + 14) != 1 || a[16] != 2 ||
        umi26_fat_u16(a + 17) != 128 || umi26_fat_u16(a + 19) != 16 ||
        a[21] != 0xf8 || umi26_fat_u16(a + 22) != 1) return 12;
    for (unsigned i = 28; i < 36; ++i) if (a[i]) return 12;
    if (read_sector(1, a) || read_sector(2, b)) return 11;
    for (unsigned i = 0; i < UMI26_FAT_SECTOR; ++i) if (a[i] != b[i]) return 8;
    if (a[0] != 0xf8 || a[1] != 0xff || a[2] != 0xff) return 13;
    if (read_sector(3, b)) return 11;
    if (b[11] != 0x10 || umi26_fat_u16(b + 20) || b[32] ||
        umi26_fat_u16(b + 28) || umi26_fat_u16(b + 30)) return 14;
    unsigned dir = umi26_fat_u16(b + 26);
    if (dir < 2 || dir > 13 || umi26_fat_link(a, dir) < 0xff8) return 15;
    fs->dir = dir;
    fs->sector = read_sector;
    return 0;
}

static void umi26_fat_unmount(struct umi26_fat *fs)
{
    fs->sector = 0;
    fs->dir = fs->first = fs->next = fs->loaded = 0;
}

/* The probe permits a strict ASCII subset of FAT 8.3 components. */
static int umi26_short_name(const char *s, unsigned len, uint8_t name[11])
{
    if (!s || !len || len > 12) return 0;
    for (unsigned i = 0; i < 11; ++i) name[i] = ' ';
    unsigned at = 0, dot = 0;
    for (unsigned i = 0; i < len; ++i) {
        unsigned c = (uint8_t)s[i];
        if (c == '.') {
            if (!i || dot || i + 1 == len) return 0;
            dot = 1;
            at = 8;
            continue;
        }
        if (c >= 'a' && c <= 'z') c -= 32;
        if (at >= (dot ? 11u : 8u) || !((c >= 'A' && c <= 'Z') ||
            (c >= '0' && c <= '9') || c == '_')) return 0;
        name[at++] = (uint8_t)c;
    }
    return 1;
}

/* 16 is a miss, distinct from malformed metadata (14) or a cycle (9). */
static int umi26_fat_lookup(struct umi26_fat *fs, unsigned parent, const char *s,
                            unsigned len, unsigned *node)
{
    uint8_t name[11];
    if (!node) return 10;
    *node = 0;
    if (!fs || !fs->sector || !umi26_short_name(s, len, name)) return 10;
    if (parent == UMI26_ROOT) {
        for (unsigned i = 0; i < 11; ++i) if (name[i] != fs->root[i]) return 16;
        if (!fs->loaded) {
            uint8_t *d = fs->entries;
            if (fs->sector(fs->dir + 2, d)) return 11;
            for (unsigned i = 0; i < 11; ++i)
                if (d[i] != ".          "[i] || d[32 + i] != "..         "[i]) return 14;
            if (d[11] != 0x10 || d[43] != 0x10 || umi26_fat_u16(d + 20) ||
                umi26_fat_u16(d + 26) != fs->dir || umi26_fat_u16(d + 52) ||
                umi26_fat_u16(d + 58)) return 14;
            fs->loaded = 1;
        }
        *node = UMI26_DIR;
        return 0;
    }
    if (parent != UMI26_DIR || !fs->loaded) return 10;
    const uint8_t *b = fs->entries + 64;
    for (unsigned i = 0; i < 11; ++i) if (name[i] != b[i]) return 16;
    if (b[11] != 0x20 || umi26_fat_u16(b + 20) || b[32] ||
        umi26_fat_u16(b + 28) != UMI26_FAT_LENGTH || umi26_fat_u16(b + 30)) return 14;
    unsigned first = umi26_fat_u16(b + 26);
    if (first < 2 || first > 13 || first == fs->dir) return 15;
    unsigned next = umi26_fat_link(fs->fat, first);
    if (next == first) return 9;
    if (next < 2 || next > 13 || next == fs->dir) return 15;
    unsigned end = umi26_fat_link(fs->fat, next);
    if (end == first || end == next) return 9;
    if (end < 0xff8) return 15;
    for (unsigned n = 2; n <= 13; ++n)
        if (n != first && n != next && n != fs->dir && umi26_fat_link(fs->fat, n)) return 15;
    fs->first = first;
    fs->next = next;
    *node = UMI26_FILE;
    return 0;
}

static int umi26_fat_range(struct umi26_fat *fs, uint64_t offset, uint64_t want,
                           const uint8_t **bytes, unsigned *length)
{
    if (!bytes || !length) return 10;
    *bytes = 0;
    *length = 0;
    if (!fs || !fs->sector || !fs->first) return 10;
    if (offset >= UMI26_FAT_LENGTH || !want) return 0;
    if (fs->loaded != 2) {
        if (fs->sector(fs->first + 2, fs->bytes) ||
            fs->sector(fs->next + 2, fs->bytes + UMI26_FAT_SECTOR)) return 11;
        fs->loaded = 2;
    }
    *bytes = fs->bytes + offset;
    unsigned left = UMI26_FAT_LENGTH - (unsigned)offset;
    *length = want < left ? (unsigned)want : left;
    return 0;
}
#endif
