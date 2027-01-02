/* Read only the generated, single-checkpoint APFS v2 test images. The
 * single-leaf and three-level variants share the same checkpoint reader.
 * No allocator, writes, encryption, snapshots or general APFS mount support.
 * Record layouts follow Apple's Apple File System Reference. */
#ifndef UMI26_APFS_H
#define UMI26_APFS_H
#include <stdint.h>

enum { UMI26_AP_BLOCK = 4096 };
typedef int (*umi26_ap_reader)(unsigned, uint8_t *);

struct umi26_ap_name { unsigned pos, len; };
struct umi26_ap_file {
    struct umi26_ap_name name;
    unsigned start, size, blocks;
};

#ifdef UMI26_LARGE_TREE
#include "umi26_tree_types.h"
enum { UMI26_AP_SECTORS = 4522 };
#else
enum { UMI26_AP_SECTORS = 1024 };
#endif
struct umi26_apfs {
#ifdef UMI26_LARGE_TREE
    struct umi26_catalog catalog;
#endif
    umi26_ap_reader sector;
    unsigned count, opened, loaded;
    struct umi26_ap_name dir;
    struct umi26_ap_file files[2];
    uint8_t leaf[UMI26_AP_BLOCK];
    /* Scratch for the container and checkpoint map until the first read. */
#ifdef UMI26_INIT_PROBE
    uint8_t bytes[13 * UMI26_AP_BLOCK];
#else
    uint8_t bytes[2 * UMI26_AP_BLOCK];
#endif
};

static unsigned umi26_ap16(const uint8_t *p)
{
    return p[0] | ((unsigned)p[1] << 8);
}

static unsigned umi26_ap32(const uint8_t *p)
{
    return umi26_ap16(p) | (umi26_ap16(p + 2) << 16);
}

static uint64_t umi26_ap64(const uint8_t *p)
{
    return umi26_ap32(p) | ((uint64_t)umi26_ap32(p + 4) << 32);
}

static int umi26_ap_equal(const uint8_t *a, const uint8_t *b, unsigned n)
{
    for (unsigned i = 0; i < n; ++i) if (a[i] != b[i]) return 0;
    return 1;
}

static int umi26_ap_object(umi26_ap_reader read_block, uint64_t at, uint8_t *b,
                           uint64_t oid, unsigned kind, unsigned sub)
{
    /* All metadata in the three-level fixture ends at sector 222. */
    if (at >= (UMI26_AP_SECTORS == 4522 ? 223 : UMI26_AP_SECTORS) || !oid) return 14;
    if (read_block((unsigned)at, b)) return 11;
    if (umi26_ap64(b + 8) != oid || umi26_ap64(b + 16) != 1 ||
        umi26_ap32(b + 24) != kind || umi26_ap32(b + 28) != sub) return 14;
    /* 1022 words. Both Fletcher accumulators fit in 64 bits before reduction. */
    uint64_t a = 0, sum = 0, mod = 0xffffffffu;
    for (unsigned i = 8; i < UMI26_AP_BLOCK; i += 4) {
        a += umi26_ap32(b + i);
        sum += a;
    }
    uint64_t lo = mod - (sum + a) % mod;
    uint64_t hi = mod - (a + lo) % mod;
    return umi26_ap32(b) == lo && umi26_ap32(b + 4) == hi ? 0 : 14;
}

static int umi26_ap_checkpoint(umi26_ap_reader read_block, struct umi26_apfs *fs)
{
    uint8_t *nx = fs->bytes, *map = nx + UMI26_AP_BLOCK, *b = fs->leaf;
    int rc = umi26_ap_object(read_block, 0, nx, 1, 0x80000001, 0);
    if (rc) return rc;
    if (umi26_ap32(nx + 32) != 0x4253584e || umi26_ap32(nx + 36) != UMI26_AP_BLOCK ||
        umi26_ap64(nx + 40) != UMI26_AP_SECTORS || umi26_ap64(nx + 64) != 2 ||
        umi26_ap32(nx + 104) != 8 || umi26_ap32(nx + 108) != 52 ||
        umi26_ap64(nx + 112) != 1 || umi26_ap64(nx + 120) != 9 ||
        umi26_ap32(nx + 180) != 1 || !umi26_ap64(nx + 184)) return 14;
    for (unsigned i = 192; i < 984; i += 8) if (umi26_ap64(nx + i)) return 14;
    rc = umi26_ap_object(read_block, 1, map, 1, 0x4000000c, 0);
    if (rc) return rc;
    if (umi26_ap32(map + 32) != 1 || umi26_ap32(map + 36) != 4) return 14;
    rc = umi26_ap_object(read_block, 2, b, 1, 0x80000001, 0);
    if (rc) return rc;
    /* Only accept a fresh image with block zero identical to the checkpoint.
     * Its descriptor map occupies slot 0, superblock slot 1, data slots 0..3. */
    if (!umi26_ap_equal(nx, b, UMI26_AP_BLOCK) ||
        umi26_ap32(b + 128) != 2 || umi26_ap32(b + 132) != 4 ||
        umi26_ap32(b + 136) || umi26_ap32(b + 140) != 2 ||
        umi26_ap32(b + 144) || umi26_ap32(b + 148) != 4) return 14;
    for (unsigned i = 3; i <= 8; ++i) {
        if (read_block(i, b)) return 11;
        for (unsigned j = 0; j < UMI26_AP_BLOCK; ++j) if (b[j]) return 14;
    }
    for (unsigned i = 0; i < 4; ++i) {
        const uint8_t *entry = map + 40 + 40 * i;
        unsigned kind = i == 0 ? 0x80000011 : i == 1 ? 0x80000005 : 0x80000002;
        unsigned sub = i < 2 ? 0 : 9;
        uint64_t oid = umi26_ap64(entry + 24), at = umi26_ap64(entry + 32);
        if (umi26_ap32(entry) != kind || umi26_ap32(entry + 4) != sub ||
            umi26_ap64(entry + 8) != UMI26_AP_BLOCK || umi26_ap64(entry + 16) ||
            at != 9 + i || (i == 0 && oid != umi26_ap64(nx + 168)) ||
            (i == 1 && oid != umi26_ap64(nx + 152))) return 14;
        for (unsigned j = 0; j < i; ++j)
            if (oid == umi26_ap64(map + 64 + 40 * j)) return 14;
        rc = umi26_ap_object(read_block, at, b, oid, kind, sub);
        if (rc) return rc;
    }
    return 0;
}

/* Resolve a virtual object through a physical OMAP. Confine both maps and
 * their targets to the six dedicated metadata blocks immediately after
 * the checkpoint area. Never truncate a 64-bit disk address to a sector. */
static int umi26_ap_resolve(umi26_ap_reader read_block, uint8_t *b, uint64_t at,
                            uint64_t oid, unsigned kind, unsigned sub)
{
    if (at < 61 || at > 66) return 14;
    int rc = umi26_ap_object(read_block, at, b, at, 0x4000000b, 0);
    if (rc) return rc;
    uint64_t root = umi26_ap64(b + 48);
    if (umi26_ap32(b + 40) != 0x40000002 || root < 61 || root > 66) return 14;
    rc = umi26_ap_object(read_block, root, b, root, 0x40000002, 11);
    if (rc) return rc;
    /* Single fixed-size key/value pair, table starts after the node header. */
    if (umi26_ap32(b + 32) != 7 || umi26_ap32(b + 36) != 1 ||
        umi26_ap16(b + 40) || umi26_ap16(b + 42) < 4 ||
        umi26_ap32(b + 4060) != UMI26_AP_BLOCK || umi26_ap32(b + 4064) != 16 ||
        umi26_ap32(b + 4068) != 16 || umi26_ap64(b + 4080) != 1 ||
        umi26_ap64(b + 4088) != 1) return 14;
    unsigned key = 56 + umi26_ap16(b + 42) + umi26_ap16(b + 56);
    unsigned back = umi26_ap16(b + 58);
    if (back < 16 || key + 16 + back > 4056) return 14;
    const uint8_t *val = b + 4056 - back;
    if (umi26_ap64(b + key) != oid || umi26_ap64(b + key + 8) != 1 ||
        umi26_ap32(val) || umi26_ap32(val + 4) != UMI26_AP_BLOCK) return 14;
    uint64_t addr = umi26_ap64(val + 8);
    if (addr < 61 || addr > 66) return 14;
    return umi26_ap_object(read_block, addr, b, oid, kind, sub);
}

#ifdef UMI26_LARGE_TREE
#include "umi26_tree.h"
#else
struct umi26_ap_record {
    const uint8_t *key, *value;
    unsigned ks, vs;
};

static int umi26_ap_drec(const struct umi26_ap_record *r, uint64_t parent,
                         const char *name, unsigned len, unsigned type)
{
    return r->ks == 13 + len && r->vs == 18 &&
        umi26_ap64(r->key) == ((uint64_t)9 << 60 | parent) &&
        (umi26_ap32(r->key + 8) & 1023) == len + 1 &&
        umi26_ap_equal(r->key + 12, (const uint8_t *)name, len + 1) &&
        umi26_ap16(r->value + 16) == type;
}

static int umi26_ap_inode(const struct umi26_ap_record *r, uint64_t parent,
                          uint64_t oid, unsigned type)
{
    return r->ks == 8 && r->vs >= 92 &&
        umi26_ap64(r->key) == ((uint64_t)3 << 60 | oid) &&
        umi26_ap64(r->value) == parent && umi26_ap64(r->value + 8) == oid &&
        (umi26_ap16(r->value + 80) & 0xf000) == type;
}

/* A directory record contains the parent ID, a length/hash pair and the
 * actual name. This tiny tree can scan the names without a hash search. */
static int umi26_ap_component(const struct umi26_ap_record *r, uint64_t parent,
                              unsigned type, struct umi26_ap_name *name, const uint8_t *base)
{
    if (r->ks < 14 || r->ks > 268 || r->vs != 18 ||
        umi26_ap64(r->key) != ((uint64_t)9 << 60 | parent) ||
        (umi26_ap32(r->key + 8) & 1023) != r->ks - 12 ||
        r->key[r->ks - 1] || umi26_ap16(r->value + 16) != type) return 0;
    const uint8_t *s = r->key + 12;
    unsigned n = r->ks - 13;
    for (unsigned j = 0; j < n; ++j)
        if (s[j] < 32 || s[j] >= 127 || s[j] == '/') return 0;
    if (s[0] == '.' && (n == 1 || (n == 2 && s[1] == '.'))) return 0;
    name->pos = (unsigned)(s - base);
    name->len = n;
    return 1;
}

static int umi26_ap_file(struct umi26_apfs *fs, unsigned slot, uint64_t dir,
                         const struct umi26_ap_record *entry,
                         const struct umi26_ap_record *inode)
{
    struct umi26_ap_file *out = &fs->files[slot];
    uint64_t oid = umi26_ap64(entry->value);
    if (oid <= dir || oid >= ((uint64_t)1 << 60) ||
        !umi26_ap_inode(inode, dir, oid, 0x8000)) return 14;
    /* One link, a name padded to eight bytes and a plain data stream. */
    unsigned n = out->name.len + 1, padded = (n + 7) & ~7u;
    const uint8_t *v = inode->value;
    if (inode->vs != 104 + padded + 40 || umi26_ap32(v + 56) != 1 ||
        (umi26_ap32(v + 68) & 0x20) || umi26_ap16(v + 92) != 2 ||
        umi26_ap16(v + 94) != padded + 40 || v[96] != 4 || umi26_ap16(v + 98) != n ||
        v[100] != 8 || umi26_ap16(v + 102) != 40 ||
        !umi26_ap_equal(v + 104, entry->key + 12, n)) return 14;
    const uint8_t *stream = v + 104 + padded;
    uint64_t size = umi26_ap64(stream), allocated = umi26_ap64(stream + 8);
#ifdef UMI26_INIT_PROBE
    if (size != UMI26_INIT_LENGTH || (umi26_ap16(v + 80) & 07777) != 0755) return 14;
#endif
    if (!size || size > sizeof(fs->bytes) || allocated != ((size + 4095) & ~4095ULL) ||
        umi26_ap64(stream + 16)) return 14;
    const struct umi26_ap_record *ref = inode + 1, *extent = inode + 2;
    if (ref->ks != 8 || ref->vs != 4 || umi26_ap64(ref->key) != ((uint64_t)6 << 60 | oid) ||
        umi26_ap32(ref->value) != 1 || extent->ks != 16 || extent->vs != 24 ||
        umi26_ap64(extent->key) != ((uint64_t)8 << 60 | oid) || umi26_ap64(extent->key + 8) ||
        umi26_ap64(extent->value) != allocated || umi26_ap64(extent->value + 16)) return 14;
    uint64_t start = umi26_ap64(extent->value + 8);
    if (start < 91 || start > 1024 - allocated / UMI26_AP_BLOCK) return 14;
    out->start = (unsigned)start;
    out->size = (unsigned)size;
    out->blocks = (unsigned)allocated / UMI26_AP_BLOCK;
    return 0;
}

static int umi26_ap_tree(struct umi26_apfs *fs)
{
    const uint8_t *b = fs->leaf;
    unsigned count = umi26_ap32(b + 36);
    if (umi26_ap32(b + 32) != 3 || (count != 10 && count != 14) ||
        umi26_ap16(b + 40) || umi26_ap16(b + 42) < 8 * count ||
        umi26_ap32(b + 4060) != UMI26_AP_BLOCK || umi26_ap64(b + 4064) ||
        umi26_ap64(b + 4080) != count || umi26_ap64(b + 4088) != 1) return 14;
    struct umi26_ap_record r[14];
    unsigned base = 56 + umi26_ap16(b + 42), keys = 0, values = 0;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *t = b + 56 + 8 * i;
        unsigned ks = umi26_ap16(t + 2), vs = umi26_ap16(t + 6);
        values += vs;
        if (ks < 8 || !vs || umi26_ap16(t) != keys || umi26_ap16(t + 4) != values ||
            base + keys + ks + values > 4056) return 14;
        r[i] = (struct umi26_ap_record){ b + base + keys, b + 4056 - values, ks, vs };
        keys += ks;
    }
    if (!umi26_ap_drec(r, 1, "private-dir", 11, 4) || umi26_ap64(r[0].value) != 3 ||
        !umi26_ap_drec(r + 1, 1, "root", 4, 4) || umi26_ap64(r[1].value) != 2 ||
        !umi26_ap_inode(r + 2, 1, 2, 0x4000) || !umi26_ap_inode(r + 4, 1, 3, 0x4000) ||
        !umi26_ap_component(r + 3, 2, 4, &fs->dir, b)) return 14;
    uint64_t dir = umi26_ap64(r[3].value);
    unsigned files = (count - 6) / 4;
    if (dir <= 3 || dir >= ((uint64_t)1 << 60) || !umi26_ap_inode(r + 5, 2, dir, 0x4000) ||
        umi26_ap32(r[5].value + 56) != files) return 14;
    /* Names are ordered by hash. Inodes are ordered by ID. Join on the
     * ID from the entry, never by the two records' relative positions. */
    unsigned used = 0;
    for (unsigned i = 0; i < files; ++i) {
        const struct umi26_ap_record *entry = r + 6 + i;
        if (!umi26_ap_component(entry, dir, 8, &fs->files[i].name, b)) return 14;
        uint64_t oid = umi26_ap64(entry->value);
        unsigned found = 0;
        for (unsigned j = 0; j < files; ++j) {
            const struct umi26_ap_record *inode = r + 6 + files + 3 * j;
            if (umi26_ap64(inode->key) != ((uint64_t)3 << 60 | oid)) continue;
            if (found || (used & (1u << j)) || umi26_ap_file(fs, i, dir, entry, inode)) return 14;
            used |= 1u << j;
            found = 1;
        }
        if (!found) return 14;
    }
    if (files == 2) {
        struct umi26_ap_file *a = fs->files, *d = a + 1;
        if ((a->name.len == d->name.len &&
             umi26_ap_equal(b + a->name.pos, b + d->name.pos, a->name.len)) ||
            (a->start < d->start + d->blocks && d->start < a->start + a->blocks)) return 14;
    }
    fs->count = files;
    return 0;
}

static int umi26_apfs_mount(struct umi26_apfs *fs, umi26_ap_reader read_block)
{
    if (!fs || fs->sector || !read_block) return 10;
    int rc = umi26_ap_checkpoint(read_block, fs);
    if (rc) return rc;
    uint8_t *b = fs->leaf;
    rc = umi26_ap_resolve(read_block, b, umi26_ap64(fs->bytes + 160),
                          umi26_ap64(fs->bytes + 184), 13, 0);
    if (rc) return rc;
    /* Single case-sensitive volume, slot zero, plaintext, no sealed tree. */
    if (umi26_ap64(b + 32) != 0x42535041 || umi26_ap64(b + 56) != 8 ||
        umi26_ap64(b + 264) != 1 || umi26_ap32(b + 116) != 2) return 14;
    rc = umi26_ap_resolve(read_block, b, umi26_ap64(b + 128), umi26_ap64(b + 136), 2, 14);
    if (rc) return rc;
    rc = umi26_ap_tree(fs);
    if (rc) return rc;
    fs->opened = fs->loaded = 0;
    fs->sector = read_block;
    return 0;
}

static int umi26_apfs_lookup(struct umi26_apfs *fs, unsigned parent, const char *s,
                             unsigned len, unsigned *node)
{
    if (!node) return 10;
    *node = 0;
    if (!fs || !fs->sector || !s || !len || len > 255 ||
        (parent != UMI26_ROOT && parent != UMI26_DIR)) return 10;
    if (parent == UMI26_ROOT) {
        if (len != fs->dir.len ||
            !umi26_ap_equal(fs->leaf + fs->dir.pos, (const uint8_t *)s, len)) return 16;
        *node = UMI26_DIR;
        return 0;
    }
    for (unsigned i = 0; i < fs->count; ++i) {
        struct umi26_ap_name name = fs->files[i].name;
        if (len != name.len || !umi26_ap_equal(fs->leaf + name.pos, (const uint8_t *)s, len))
            continue;
        if (fs->opened != i + 1) fs->loaded = 0;
        fs->opened = i + 1;
        *node = UMI26_FILE;
        return 0;
    }
    return 16;
}

static int umi26_apfs_range(struct umi26_apfs *fs, uint64_t offset, uint64_t want,
                            const uint8_t **bytes, unsigned *length)
{
    if (!bytes || !length) return 10;
    *bytes = 0;
    *length = 0;
    if (!fs || !fs->sector || !fs->opened) return 10;
    const struct umi26_ap_file *file = &fs->files[fs->opened - 1];
    if (offset >= file->size || !want) return 0;
    if (!fs->loaded) {
        for (unsigned i = 0; i < file->blocks; ++i)
            if (fs->sector(file->start + i, fs->bytes + i * UMI26_AP_BLOCK)) return 11;
        fs->loaded = 1;
    }
    unsigned left = file->size - (unsigned)offset;
    *length = want < left ? (unsigned)want : left;
    *bytes = fs->bytes + offset;
    return 0;
}

static void umi26_apfs_unmount(struct umi26_apfs *fs)
{
    fs->sector = 0;
    fs->count = fs->loaded = fs->opened = 0;
}
#endif /* UMI26_LARGE_TREE */
#endif
