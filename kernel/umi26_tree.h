/* Bounded, single-transaction APFS reader for the generated three-level
 * volume. Use a queue in mount storage, never recurse on the kernel stack.
 * All object IDs and block numbers are checked before narrowing. */
static int tree_mapping(struct umi26_apfs *fs, umi26_ap_reader read_block,
                        uint64_t at, uint64_t base)
{
    struct umi26_catalog *c = &fs->catalog;
    uint8_t *b = fs->leaf;
    if (at != 64 || !base || base > UINT64_MAX - UMI26_TREE_NODES) return 14;
    int rc = umi26_ap_object(read_block, at, b, at, 0x4000000b, 0);
    if (rc) return rc;
    uint64_t root = umi26_ap64(b + 48);
    if (root != 65 || umi26_ap32(b + 40) != 0x40000002) return 14;
    uint64_t children[2] = {0}, separators[2] = {0};
    unsigned used = 0;
    for (unsigned page = 0; page < 3; ++page) {
        uint64_t where = page ? children[page - 1] : root;
        rc = umi26_ap_object(read_block, where, b, where, page ? 0x40000003 : 0x40000002, 11);
        if (rc) return rc;
        unsigned n = umi26_ap32(b + 36), table = umi26_ap16(b + 42);
        unsigned top = page ? 4096 : 4056, width = page ? 16 : 8;
        if (umi26_ap32(b + 32) != (page ? 6u : 0x10005u) || umi26_ap16(b + 40) ||
            !n || n > 155 || table < n * 4 || 56 + table + n * (16 + width) > top) return 14;
        if (!page && (n != 2 || umi26_ap32(b + 4056) != 16 ||
            umi26_ap32(b + 4060) != 4096 || umi26_ap32(b + 4064) != 16 ||
            umi26_ap32(b + 4068) != 16 || umi26_ap64(b + 4080) != UMI26_TREE_NODES ||
            umi26_ap64(b + 4088) != 3)) return 14;
        for (unsigned j = 0; j < n; ++j) {
            const uint8_t *t = b + 56 + 4 * j;
            if (umi26_ap16(t) != 16 * j || umi26_ap16(t + 2) != width * (j + 1)) return 14;
            const uint8_t *k = b + 56 + table + 16 * j;
            const uint8_t *v = b + top - width * (j + 1);
            uint64_t oid = umi26_ap64(k);
            if (umi26_ap64(k + 8) != 1) return 14;
            if (!page) {
                uint64_t child = umi26_ap64(v);
                if (child < 66 || child > 67 || (j && child == children[0])) return 14;
                children[j] = child;
                separators[j] = oid;
            } else {
                uint64_t addr = umi26_ap64(v + 8);
                if (used >= UMI26_TREE_NODES || (!j && oid != separators[page - 1]) ||
                    oid != base + used || umi26_ap32(v) || umi26_ap32(v + 4) != 4096 ||
                    addr < 68 || addr >= 68 + UMI26_TREE_NODES) return 14;
                /* Reuse the scheduled bitmap until the map is complete. */
                if (c->scheduled[addr - 68]++) return 14;
                c->physical[used++] = (uint16_t)addr;
            }
        }
    }
    for (unsigned i = 0; i < UMI26_TREE_NODES; ++i) c->scheduled[i] = 0;
    return used == UMI26_TREE_NODES ? 0 : 14;
}

static int tree_name(const struct umi26_item *item, const uint8_t *name, unsigned n)
{
    return n == item->length && umi26_ap_equal((const uint8_t *)item->name, name, n);
}

/* Entries precede the children they name in this fixture. Check every
 * name against its own inode and every file against a distinct extent. */
static int tree_record(struct umi26_catalog *c, const uint8_t *k, unsigned ks,
                       const uint8_t *v, unsigned vs)
{
    /* The item state advances from a directory entry to its inode.
     * A file must then supply one stream reference and one extent.
     * 1,2 are directories. 3,4,5,6 are regular files. */
    uint64_t key = umi26_ap64(k), oid = key & 0x0fffffffffffffffULL;
    unsigned kind = (unsigned)(key >> 60);
    if (!oid || oid >= UMI26_TREE_LIMIT) return 0;
    uint64_t order = (oid << 4) | kind;
    unsigned hash = kind == 9 && ks >= 12 ? umi26_ap32(k + 8) >> 10 : 0;
    if (order < c->previous || (order == c->previous && hash <= c->hash)) return 0;
    c->previous = order;
    c->hash = hash;
    struct umi26_item *p = &c->items[oid];
    if (kind == 9) {
        if (ks < 14 || ks > 24 || vs != 18 || k[ks - 1] ||
            (umi26_ap32(k + 8) & 1023) != ks - 12 || (oid != 1 && p->state != 2)) return 0;
        unsigned len = ks - 13, type = umi26_ap16(v + 16);
        uint64_t id = umi26_ap64(v);
        if (id <= oid || id >= UMI26_TREE_LIMIT || (type != 4 && type != 8) ||
            c->items[id].state || !p->children) return 0;
        const uint8_t *s = k + 12;
        for (unsigned j = 0; j < len; ++j)
            if (s[j] < 32 || s[j] >= 127 || s[j] == '/') return 0;
        if (s[0] == '.' && (len == 1 || (len == 2 && s[1] == '.'))) return 0;
        for (unsigned n = p->first; n; n = c->items[n].next)
            if (tree_name(&c->items[n], s, len)) return 0;
        struct umi26_item *item = &c->items[id];
        item->state = type == 4 ? 1 : 3;
        item->length = (uint8_t)len;
        item->parent = (uint16_t)oid;
        for (unsigned j = 0; j < len; ++j) item->name[j] = (char)s[j];
        item->next = p->first;
        p->first = (uint16_t)id;
        --p->children;
        return 1;
    }
    if (kind == 3) {
        if (ks != 8 || vs < 100 || (p->state != 1 && p->state != 3) ||
            umi26_ap64(v) != p->parent || umi26_ap64(v + 8) != oid ||
            (umi26_ap32(v + 68) & 0x20)) return 0;
        unsigned dir = p->state == 1, mode = umi26_ap16(v + 80) & 0xf000;
        unsigned name = p->length + 1, size = (name + 7) & ~7u, start = dir ? 100 : 104;
        unsigned bytes = size + (dir ? 0 : 40), count = umi26_ap32(v + 56);
        if (vs != start + bytes || umi26_ap16(v + 92) != (dir ? 1 : 2) ||
            umi26_ap16(v + 94) != bytes || v[96] != 4 || umi26_ap16(v + 98) != name ||
            !tree_name(p, v + start, name - 1) || v[start + name - 1]) return 0;
        if (dir) {
            if (mode != 0x4000 || count > 100) return 0;
            p->children = (uint8_t)count;
            ++c->dirs;
        } else {
            const uint8_t *stream = v + start + size;
            if (mode != 0x8000 || count != 1 || v[100] != 8 || umi26_ap16(v + 102) != 40 ||
                umi26_ap64(stream) != UMI26_TREE_BYTES || umi26_ap64(stream + 8) != 8192 ||
                umi26_ap64(stream + 16)) return 0;
        }
        ++p->state;
        return 1;
    }
    if (kind == 6 && p->state == 4 && ks == 8 && vs == 4 && umi26_ap32(v) == 1) {
        p->state = 5;
        return 1;
    }
    if (kind != 8 || p->state != 5 || ks != 16 || vs != 24 || umi26_ap64(k + 8) ||
        umi26_ap64(v) != 8192 || umi26_ap64(v + 16)) return 0;
    uint64_t addr = umi26_ap64(v + 8);
    if (addr < 266 || addr > 4264 || (addr & 1) || c->occupied[(addr - 266) / 2]++) return 0;
    p->start = (uint16_t)addr;
    p->state = 6;
    ++c->files;
    return 1;
}

static int tree_walk(struct umi26_apfs *fs, umi26_ap_reader read_block, uint64_t base)
{
    struct umi26_catalog *c = &fs->catalog;
    uint8_t *b = fs->leaf;
    c->items[1].children = 2;
    c->scheduled[0] = 1;
    c->queue[0].level = 2;
    c->pending = 1;
    for (unsigned step = 0; step < c->pending; ++step) {
        const struct umi26_branch *branch = &c->queue[step];
        unsigned idx = branch->index, level = branch->level;
        int rc = umi26_ap_object(read_block, c->physical[idx], b, base + idx, step ? 3 : 2, 14);
        if (rc) return rc;
        unsigned n = umi26_ap32(b + 36), table = umi26_ap16(b + 42);
        unsigned data = 56 + table, top = step ? 4096 : 4056;
        if (umi26_ap16(b + 32) != (!step ? 1 : level ? 0 : 2) ||
            umi26_ap16(b + 34) != level || !n || n > 256 || umi26_ap16(b + 40) ||
            table < n * 8 || data > top) return 14;
        if (!step && (umi26_ap32(b + 4056) != 64 || umi26_ap32(b + 4060) != 4096 ||
            umi26_ap64(b + 4064) || umi26_ap64(b + 4080) != UMI26_TREE_RECORDS ||
            umi26_ap64(b + 4088) != UMI26_TREE_NODES)) return 14;
        unsigned keys = 0, values = 0;
        for (unsigned j = 0; j < n; ++j) {
            const uint8_t *t = b + 56 + 8 * j;
            unsigned ks = umi26_ap16(t + 2), vs = umi26_ap16(t + 6);
            values += vs;
            /* These generated nodes are packed from both ends. */
            if (ks < 8 || ks > 24 || !vs || umi26_ap16(t) != keys ||
                umi26_ap16(t + 4) != values || data + keys + ks + values > top) return 14;
            const uint8_t *k = b + data + keys, *v = b + top - values;
            keys += ks;
            if (!j && step && (ks != branch->length ||
                !umi26_ap_equal(k, branch->first, ks))) return 14;
            if (level) {
                if (vs != 8 || c->pending >= UMI26_TREE_NODES) return 14;
                uint64_t ref = umi26_ap64(v);
                if (ref < base || ref - base >= UMI26_TREE_NODES || c->scheduled[ref - base]++)
                    return 14;
                struct umi26_branch *next = &c->queue[c->pending++];
                next->index = (uint16_t)(ref - base);
                next->level = (uint8_t)(level - 1);
                next->length = (uint8_t)ks;
                for (unsigned x = 0; x < ks; ++x) next->first[x] = k[x];
            } else {
                if (!tree_record(c, k, ks, v, vs)) return 14;
                ++c->records;
            }
        }
        if (umi26_ap16(b + 44) != keys || umi26_ap16(b + 46) != top - data - keys - values)
            return 14;
    }
    if (c->pending != UMI26_TREE_NODES || c->records != UMI26_TREE_RECORDS ||
        c->files != UMI26_TREE_FILES || c->dirs != 42 || c->items[2].state != 2 ||
        !tree_name(&c->items[2], (const uint8_t *)"root", 4)) return 14;
    for (unsigned i = 1; i < UMI26_TREE_LIMIT; ++i) {
        const struct umi26_item *p = &c->items[i];
        if (p->children || (p->state && p->state != 2 && p->state != 6)) return 14;
    }
    return 0;
}

/* A failed walk never publishes its partial index. */
static int umi26_tree_mount(struct umi26_apfs *fs, umi26_ap_reader read_block)
{
    if (!fs || fs->sector || !read_block) return 10;
    __builtin_memset(&fs->catalog, 0, sizeof(fs->catalog));
    int rc = umi26_ap_checkpoint(read_block, fs);
    if (rc) return rc;
    uint8_t *b = fs->leaf;
    rc = umi26_ap_resolve(read_block, b, umi26_ap64(fs->bytes + 160),
                          umi26_ap64(fs->bytes + 184), 13, 0);
    if (rc) return rc;
    if (umi26_ap64(b + 32) != 0x42535041 || umi26_ap64(b + 56) != 8 ||
        umi26_ap64(b + 264) != 1 || umi26_ap32(b + 116) != 2) return 14;
    uint64_t base = umi26_ap64(b + 136);
    rc = tree_mapping(fs, read_block, umi26_ap64(b + 128), base);
    if (!rc) rc = tree_walk(fs, read_block, base);
    if (rc) return rc;
    fs->loaded = 0;
    fs->sector = read_block;
    return 0;
}

static int umi26_tree_lookup(struct umi26_apfs *fs, unsigned parent,
                             const char *name, unsigned length, unsigned *out)
{
    if (!out) return 10;
    *out = 0;
    if (!fs || !fs->sector || !name || !length || parent >= UMI26_TREE_LIMIT ||
        fs->catalog.items[parent].state != 2) return 10;
    const struct umi26_item *items = fs->catalog.items;
    for (unsigned id = items[parent].first; id; id = items[id].next) {
        if (tree_name(&items[id], (const uint8_t *)name, length)) {
            *out = id;
            return 0;
        }
    }
    return 16;
}

static int umi26_tree_range(struct umi26_apfs *fs, unsigned id, uint64_t offset, uint64_t want,
                           const uint8_t **bytes, unsigned *length)
{
    if (!bytes || !length) return 10;
    *bytes = 0;
    *length = 0;
    if (!fs || !fs->sector || id >= UMI26_TREE_LIMIT || fs->catalog.items[id].state != 6)
        return 10;
    if (!want || offset >= UMI26_TREE_BYTES) return 0;
    if (fs->loaded != id) {
        fs->loaded = 0;
        unsigned first = fs->catalog.items[id].start;
        for (unsigned j = 0; j < 2; ++j)
            if (fs->sector(first + j, fs->bytes + 4096 * j)) return 11;
        fs->loaded = id;
    }
    unsigned left = UMI26_TREE_BYTES - (unsigned)offset;
    *bytes = fs->bytes + offset;
    *length = want < left ? (unsigned)want : left;
    return 0;
}
