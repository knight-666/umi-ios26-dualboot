/* QEMU-only devfs tree and private or root VFS dispatch before bsd_init. */
#if !defined(UMI26_VOLUME_PROBE) || !defined(UMI26_QEMU_PAIRED)
#error "Only the virtual volume profile may create a test node"
#endif
#define VOLUME_NODE "umi26test0"
_Static_assert(UMI26_FAT_SECTOR == UMI26_BLOCK_SIZE, "sector size");
static struct {
    void *handle;
    dev_t device;
    unsigned mode, status, length, sum, ran, checked;
#ifdef UMI26_LARGE_TREE
    uint8_t samples[UMI26_TREE_BATCH][PAD + UMI26_TREE_BYTES + PAD];
#elif defined(UMI26_INIT_PROBE)
    uint8_t file[PAD + UMI26_INIT_LENGTH + PAD];
#else
    uint8_t file[PAD + UMI26_FAT_LENGTH + PAD];
#endif
#if defined(UMI26_ROOT_PROBE) && defined(UMI26_SECOND_TREE)
#define UMI26_ROOT_SIBLING 1
    uint8_t sibling[PAD + UMI26_AP_BLOCK + PAD];
#endif
} volume;

/* Keep the lock while examining backing entries. Only the scalar device
 * number escapes. No internal directory pointer is kept after removal. */
static int volume_lookup(int present, dev_t *found)
{
    if (!dev_root || !dev_root->de_dnp) return 0;
    DEVFS_LOCK();
    devdirent_t *link = dev_findname(dev_root->de_dnp, VOLUME_NODE);
    int ok = !link;
    if (present) {
        devnode_t *n = link ? link->de_dnp : NULL;
        ok = n && link == volume.handle && n->dn_type == DEV_BDEV &&
            n->dn_uid == 0 && n->dn_gid == 0 && (n->dn_mode & 0777) == 0400 &&
            n->dn_typeinfo.dev == run.dev;
        if (ok && found) *found = n->dn_typeinfo.dev;
    }
    DEVFS_UNLOCK();
    return ok;
}

#ifdef UMI26_ROOT_PROBE
int umi26_volume_root_init(void);
#endif

static int volume_create(void)
{
#ifdef UMI26_ROOT_PROBE
    if (!umi26_volume_root_init() || !volume_lookup(0, NULL)) return 0;
#else
    if (dev_root || devfs_sinit() || !volume_lookup(0, NULL)) return 0;
#endif
    volume.handle = devfs_make_node(run.dev, DEVFS_BLOCK, 0, 0, 0400, VOLUME_NODE);
    return volume.handle && volume_lookup(1, &volume.device);
}

static void volume_remove(void)
{
    if (!volume.handle) {
        fail(20);
        return;
    }
    devfs_remove(volume.handle);
    volume.handle = NULL;
    if (!volume_lookup(0, NULL) || !volume.checked) fail(21);
}

__attribute__((noinline)) int
umi26_volume_read_sector(unsigned lba, uint8_t *dst)
{
    /* The filesystem selects each sector. Validate the observed order. */
    unsigned i = run.sent;
    dev_t dev;
    if (!dst || !run.opened || run.finished || i >= run.target || lba >= UMI26_STORED_BLOCKS ||
#ifdef UMI26_APFS_FIXTURE
#ifdef UMI26_LARGE_TREE
        (i < 175 && lba != (i < 13 ? i : i + 48)) ||
        /* The test visits four different directory groups in each batch. */
        (i >= 175 && lba != 266 + 2 * (((i - 175) / 2) % UMI26_TREE_BATCH * UMI26_TREE_ROUNDS +
            (i - 175) / (2 * UMI26_TREE_BATCH)) + (i - 175) % 2) ||
#else
        (i < 19 && lba != (i < 13 ? i : i + 48)) ||
#ifdef UMI26_INIT_PROBE
        (i >= 19 && lba != 91 + i - 19) ||
#elif defined(UMI26_ROOT_SIBLING)
        (i >= 19 && lba != (i == 21 ? 91 : 92 + (i - 19) % 3)) ||
#else
        (i >= 19 && lba < 91) ||
#endif
#endif
#else
        (i < 4 ? lba != i : lba < 4) ||
#endif
        run.done != i || run.checks != i || !ready() ||
        !volume_lookup(1, &dev) || dev != volume.device) return 1;
    memset(output, FILL, sizeof(output));
    memset(&request, 0, sizeof(request));
    request.b_lflags = BL_BUSY;
    request.b_dev = dev;
    buf_setflags(&request, B_RAW | B_READ);
    buf_setblkno(&request, lba);
    buf_setsize(&request, UMI26_BLOCK_SIZE);
    buf_setcount(&request, UMI26_BLOCK_SIZE);
    buf_setdataptr(&request, (uintptr_t)(output + PAD));
    if (buf_setcallback(&request, umi26_block_done, &run)) return 1;
    ++run.sent;
    bdevsw[major(dev)].d_strategy(&request);
    if (run.error || run.sent != run.done || run.sent != run.strategies ||
        !(request.b_flags & B_DONE) || (request.b_flags & B_ERROR) ||
        buf_error(&request) || buf_resid(&request) || buf_count(&request) != UMI26_BLOCK_SIZE ||
        buf_device(&request) != dev || buf_blkno(&request) != lba) return 1;
    for (unsigned n = 0; n < sizeof(output); ++n) {
        unsigned off = n - PAD;
#ifdef UMI26_LARGE_TREE
        /* There is no second raw copy in the guest. Check both guards here.
         * The walker verifies metadata and the second worker checks payload. */
        if (off < UMI26_BLOCK_SIZE) continue;
        uint8_t expected = FILL;
#else
        uint8_t expected = off < UMI26_BLOCK_SIZE ? media[lba * UMI26_BLOCK_SIZE + off] : FILL;
#endif
        if (output[n] != expected) return 1;
    }
    memcpy(dst, output + PAD, UMI26_BLOCK_SIZE);
#ifdef UMI26_LARGE_TREE
    /* Faults affect decoded metadata, never the block container. */
    if ((volume.mode == 8 && lba == 1) || (volume.mode == 9 && lba == 222)) dst[123] ^= 1;
#endif
    request.b_lflags = 0;
    run.bytes += UMI26_BLOCK_SIZE;
    ++run.good;
    ++run.checks;
    return 0;
}

#include "umi26_vfs.h"

__attribute__((noinline)) void
umi26_volume_run(unsigned i)
{
#ifdef UMI26_LARGE_TREE
    if (i) {
        if (i >= UMI26_TREE_ROUNDS || volume.mode != 2 || !root_accepted ||
            volume.ran != i || volume.checked != i || run.finished || !run.opened || run.error) {
            fail(22);
            return;
        }
        memset(volume.samples, FILL, sizeof(volume.samples));
        ++volume.ran;
        if (!test_paths(vfs_context_kernel())) fail(25);
        return;
    }
#endif
#ifdef UMI26_ROOT_PROBE
    if (i || volume.ran || run.finished || run.opened) {
#else
    if (i || volume.ran || run.finished || !run.opened) {
#endif
        fail(22);
        return;
    }
    volume.ran = 1;
#ifdef UMI26_LARGE_TREE
    memset(volume.samples, FILL, sizeof(volume.samples));
#else
    memset(volume.file, FILL, sizeof(volume.file));
#endif
#ifdef UMI26_ROOT_SIBLING
    memset(volume.sibling, FILL, sizeof(volume.sibling));
#endif
    if (!volume_dispatch()) fail(25);
}

__attribute__((noinline)) void
umi26_volume_check(unsigned i)
{
#ifdef UMI26_APFS_FIXTURE
    unsigned wanted = volume.mode == 2 ? 0 : 14;
#else
    unsigned wanted = volume.mode == 2 ? 0 : volume.mode;
#endif
#ifdef UMI26_LARGE_TREE
    unsigned length = wanted ? 0 : UMI26_TREE_BYTES;
    unsigned files = (i + 1) * UMI26_TREE_BATCH;
    if (i >= UMI26_TREE_ROUNDS || (wanted && i) || volume.ran != i + 1 ||
        volume.checked != i || volume.status != wanted || volume.length != files * length ||
        run.checks != (wanted ? run.target : 175 + 2 * files) || !volume_lookup(1, NULL)) {
        fail(23);
        return;
    }
    for (unsigned f = 0; f < UMI26_TREE_BATCH; ++f) {
        unsigned number = f * UMI26_TREE_ROUNDS + i;
        char line[] = "file 0000\n";
        for (unsigned digit = 0; digit < 4; ++digit) {
            line[8 - digit] += number % 10;
            number /= 10;
        }
        for (unsigned n = 0; n < sizeof(volume.samples[f]); ++n) {
            unsigned off = n - PAD;
            uint8_t expected = off < length ? line[off % 10] : FILL;
            if (volume.samples[f][n] != expected) {
                fail(24);
                return;
            }
            if (off < length) volume.sum += expected;
        }
    }
#else
#ifdef UMI26_INIT_PROBE
    unsigned length = wanted ? 0 : UMI26_INIT_LENGTH;
#else
    unsigned length = wanted ? 0 : UMI26_FAT_LENGTH;
#endif
    unsigned total = length;
#ifdef UMI26_ROOT_SIBLING
    unsigned other = wanted ? 0 : UMI26_AP_BLOCK;
    total += other;
    for (unsigned n = 0; n < sizeof(volume.sibling); ++n) {
        unsigned off = n - PAD;
        if (volume.sibling[n] != (off < other ? 'X' : FILL)) {
            fail(24);
            return;
        }
        if (off < other) volume.sum += volume.sibling[n];
    }
#endif
    if (i || !volume.ran || volume.checked || volume.status != wanted ||
        volume.length != total || run.checks != run.target || !volume_lookup(1, NULL)) {
        fail(23);
        return;
    }
    for (unsigned n = 0; n < sizeof(volume.file); ++n) {
        unsigned off = n - PAD;
#ifdef UMI26_INIT_PROBE
        uint8_t expected = off < length ? media[91 * UMI26_BLOCK_SIZE + off] : FILL;
#else
        uint8_t expected = off < length ? 'A' + off % 26 : FILL;
#endif
        if (volume.file[n] != expected) {
            fail(24);
            return;
        }
        if (off < length) volume.sum += volume.file[n];
    }
#endif
    volume.checked = i + 1;
}
