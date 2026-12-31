/* Single-file FAT12 fixture for the paired, synchronous XNU test.
 * Accept only our 16-sector layout. No boot code, disk writes or allocation. */
#ifndef UMI26_FAT12_H
#define UMI26_FAT12_H
#include <stdint.h>

enum { UMI26_FAT_SECTOR = 4096, UMI26_FAT_LENGTH = 5000 };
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
    }
    uint8_t *root = media + 3 * UMI26_FAT_SECTOR;
    for (unsigned i = 0; i < 11; ++i) root[i] = umi26_fat_name[i];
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

/* One reader, no concurrent calls. Each successful callback supplies
 * one full sector. Reuse the metadata buffers to stage both data sectors
 * before returning any bytes, so a failed second read leaves out intact. */
static int umi26_fat_read(int (*read_sector)(unsigned, uint8_t *),
                          uint8_t *out, unsigned capacity, unsigned *length)
{
    static uint8_t a[UMI26_FAT_SECTOR], b[UMI26_FAT_SECTOR];
    if (!length) return 10;
    *length = 0;
    if (!read_sector || !out || capacity < UMI26_FAT_LENGTH) return 10;
    if (read_sector(0, a)) return 11;
    if (a[510] != 0x55 || a[511] != 0xaa || umi26_fat_u16(a + 11) != UMI26_FAT_SECTOR ||
        a[13] != 1 || umi26_fat_u16(a + 14) != 1 || a[16] != 2 ||
        umi26_fat_u16(a + 17) != 128 || umi26_fat_u16(a + 19) != 16 ||
        a[21] != 0xf8 || umi26_fat_u16(a + 22) != 1) return 12;
    for (unsigned i = 28; i < 36; ++i) if (a[i]) return 12;
    if (read_sector(1, a) || read_sector(2, b)) return 11;
    for (unsigned i = 0; i < sizeof(a); ++i) if (a[i] != b[i]) return 8;
    if (a[0] != 0xf8 || a[1] != 0xff || a[2] != 0xff) return 13;
    if (read_sector(3, b)) return 11;
    for (unsigned i = 0; i < 11; ++i) if (b[i] != umi26_fat_name[i]) return 14;
    if (b[11] != 0x20 || umi26_fat_u16(b + 20) || b[32] ||
        umi26_fat_u16(b + 28) != UMI26_FAT_LENGTH || umi26_fat_u16(b + 30)) return 14;

    unsigned first = umi26_fat_u16(b + 26);
    if (first < 2 || first > 13) return 15;
    unsigned next = umi26_fat_link(a, first);
    if (next == first) return 9;
    if (next < 2 || next > 13) return 15;
    unsigned end = umi26_fat_link(a, next);
    if (end == first || end == next) return 9;
    if (end < 0xff8) return 15;
    for (unsigned n = 2; n <= 13; ++n)
        if (n != first && n != next && umi26_fat_link(a, n)) return 15;

    if (read_sector(4 + first - 2, a) || read_sector(4 + next - 2, b)) return 11;
    for (unsigned i = 0; i < UMI26_FAT_LENGTH; ++i)
        out[i] = i < sizeof(a) ? a[i] : b[i - sizeof(a)];
    *length = UMI26_FAT_LENGTH;
    return 0;
}
#endif
