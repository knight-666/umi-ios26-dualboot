/* QEMU only. Register a real BSD block-device switch before bsd_init.
 * No user buffers, persistent storage or normal buffer pool. */
#include "umi26_block.h"
#include "umi26_ramdisk.h"
#include <sys/param.h>
#include <sys/mount.h>
#include <sys/proc.h>
#include <sys/buf.h>
#include <sys/buf_internal.h>
#include <sys/fcntl.h>
#include <sys/conf.h>
#include <sys/disk.h>
#include <sys/stat.h>
#include <libkern/libkern.h>

#define GOOD_REQUESTS 136u
#define ALL_REQUESTS (GOOD_REQUESTS + 8u)
#define PAD 64u
#define FILL 0xa5u
#define BLOCK_MAGIC 0x214b4c42494d55ULL

#ifdef UMI26_VOLUME_PROBE
#include <os/refcnt.h>
#include <miscfs/devfs/devfs.h>
#include <miscfs/devfs/devfsdefs.h>
#include <sys/vnode_internal.h>
#include <sys/mount_internal.h>
#include <sys/uio_internal.h>
#include <sys/vnode_if.h>
#include "umi26_fat12.h"
#ifdef UMI26_APFS_FIXTURE
#include "umi26_apfs.h"
#endif
volatile uint64_t umi26_volume_result[8] __attribute__((aligned(128)));
#else
volatile uint64_t umi26_block_result[8] __attribute__((aligned(128)));
#endif
#ifdef UMI26_APFS_FIXTURE
uint8_t umi26_volume_apfs[UMI26_STORED_BYTES] __attribute__((aligned(16384))) = {
#include <umi26_apfs_fixture.h>
};
#define media umi26_volume_apfs
static uint8_t output[UMI26_BLOCK_SIZE + 2 * PAD] __attribute__((aligned(128)));
#else
static uint8_t media[UMI26_DISK_BYTES] __attribute__((aligned(16384)));
static uint8_t output[UMI26_DISK_BYTES + 2 * PAD] __attribute__((aligned(128)));
#endif
static struct buf request;
static struct {
    int slot, error;
    dev_t dev;
    unsigned opened, finished, flags, target, sent, strategies, done, checks;
    unsigned good, rejected, expected_error, expected_bytes, expected_offset;
    uint64_t bytes;
} run;

static void fail(int code)
{
    if (!run.error) run.error = code;
}

static int block_open(dev_t dev, int flags, int type, struct proc *p)
{
    (void)p;
    if (run.slot < 0 || dev != run.dev || type != S_IFBLK) return ENXIO;
    if (flags != FREAD) return EROFS;
    if (run.opened) return EBUSY;
    run.opened = 1;
    return 0;
}

static int block_close(dev_t dev, int flags, int type, struct proc *p)
{
    (void)p;
    if (dev != run.dev || !run.opened || type != S_IFBLK || flags != FREAD) return ENXIO;
    run.opened = 0;
    return 0;
}

#ifdef UMI26_ROOT_PROBE
static uint32_t logical_size = UMI26_BLOCK_SIZE, geometry_changes;
#endif

static int block_size(dev_t dev)
{
#ifdef UMI26_ROOT_PROBE
    return run.opened && dev == run.dev ? (int)logical_size : 0;
#else
    return run.opened && dev == run.dev ? UMI26_BLOCK_SIZE : 0;
#endif
}

static int block_ioctl(dev_t dev, u_long cmd, caddr_t data, int flags, struct proc *p)
{
    (void)p;
    if (!run.opened || dev != run.dev) return ENXIO;
#ifdef UMI26_ROOT_PROBE
    /* spec_open temporarily counts logical 512-byte units, then restores
     * the original block size. No data write or reformat is involved. */
    if (cmd == DKIOCSETBLOCKSIZE) {
        if (!data || flags != FWRITE || run.sent || geometry_changes >= 2) return EINVAL;
        uint32_t requested = *(uint32_t *)data;
        if (requested != (geometry_changes ? UMI26_BLOCK_SIZE : 512)) return EINVAL;
        ++geometry_changes;
        logical_size = requested;
        return 0;
    }
    if (flags != FREAD && flags != 0) return EROFS;
#else
    if (flags != FREAD) return EROFS;
#endif
    if (!data) return EINVAL;
    switch (cmd) {
#ifdef UMI26_ROOT_PROBE
    case DKIOCGETBLOCKSIZE: *(uint32_t *)data = logical_size; break;
    case DKIOCGETBLOCKCOUNT: *(uint64_t *)data = UMI26_DISK_BYTES / logical_size; break;
#else
    case DKIOCGETBLOCKSIZE: *(uint32_t *)data = UMI26_BLOCK_SIZE; break;
    case DKIOCGETBLOCKCOUNT: *(uint64_t *)data = UMI26_BLOCKS; break;

#endif
    case DKIOCISWRITABLE: *(uint32_t *)data = 0; break;
    default: return ENOTTY;
    }
    return 0;
}

static int block_dump(void) { return EROFS; }

/* A callback owns this fixed request until the checking worker consumes it.
 * B_RAW prevents vnode write accounting. B_CALL avoids the uninitialized
 * system buffer pool. buf_biodone sets B_DONE and detaches the callback. */
__attribute__((noinline)) void
umi26_block_done(buf_t bp, void *token)
{
    ++run.done;
    if (bp != &request || token != &run || run.done != run.sent ||
        run.done != run.strategies || !(bp->b_flags & B_DONE) ||
        (bp->b_flags & B_CALL) || bp->b_iodone || bp->b_transaction) fail(12);
}

__attribute__((noinline)) void
umi26_block_strategy(buf_t bp)
{
    if (bp != &request) {
        fail(13);
        return;
    }
    ++run.strategies;
    uint32_t length = buf_count(bp);
    daddr64_t first = buf_blkno(bp);
    int error = 0;
    if (!run.opened || buf_device(bp) != run.dev) error = ENXIO;
    else if (!(buf_flags(bp) & B_READ)) error = EROFS;
#ifdef UMI26_ROOT_PROBE
    else if (logical_size != UMI26_BLOCK_SIZE || geometry_changes != 2) error = EINVAL;
#endif
    else if (first < 0 || !length || length % UMI26_BLOCK_SIZE ||
             buf_size(bp) > sizeof(output) - 2 * PAD || length > buf_size(bp) ||
             buf_dataptr(bp) != (uintptr_t)(output + PAD)) error = EINVAL;
    else if (!umi26_ramdisk_transfer(media, sizeof(media), UMI26_DISK_READ,
                                  (uint64_t)first, length / UMI26_BLOCK_SIZE,
                                  output + PAD, buf_size(bp))) error = EINVAL;
    buf_setresid(bp, error ? length : 0);
    buf_seterror(bp, error);
    buf_biodone(bp);
}

static const struct bdevsw ops = {
    .d_open = block_open, .d_close = block_close, .d_strategy = umi26_block_strategy,
    .d_ioctl = block_ioctl, .d_dump = block_dump, .d_psize = block_size, .d_type = D_DISK,
};

static int ready(void)
{
    return run.slot >= 8 && run.slot <= 15 && major(run.dev) == run.slot &&
        minor(run.dev) == 0 && !memcmp(&bdevsw[run.slot], &ops, sizeof(ops));
}

static int geometry(const struct bdevsw *entry)
{
    uint32_t size = 0, writable = 1;
    uint64_t count = 0;
    return !entry->d_ioctl(run.dev, DKIOCGETBLOCKSIZE, (caddr_t)&size, FREAD, NULL) &&
        !entry->d_ioctl(run.dev, DKIOCGETBLOCKCOUNT, (caddr_t)&count, FREAD, NULL) &&
        !entry->d_ioctl(run.dev, DKIOCISWRITABLE, (caddr_t)&writable, FREAD, NULL) &&
        size == UMI26_BLOCK_SIZE && count == UMI26_BLOCKS && !writable &&
        entry->d_psize(run.dev) == (int)size &&
        entry->d_ioctl(run.dev, 0, (caddr_t)&size, FREAD, NULL) == ENOTTY &&
        entry->d_dump() == EROFS;
}

#ifdef UMI26_VOLUME_PROBE
#include "umi26_volume.h"
#endif

unsigned umi26_block_init(unsigned mode)
{
    run.slot = -1;
#ifdef UMI26_VOLUME_PROBE
    volume.mode = mode;
#ifdef UMI26_APFS_FIXTURE
#ifdef UMI26_LARGE_TREE
    run.target = mode == 8 ? 2 : mode == 9 ? 175 : 175 + 2 * UMI26_TREE_FILES;
#else
    run.target = mode == 8 ? 2 : mode == 9 ? 19 : 21;
#ifdef UMI26_INIT_PROBE
    if (mode == 2) run.target = 32;
#endif
#if defined(UMI26_ROOT_PROBE) && defined(UMI26_SECOND_TREE)
    if (mode == 2) run.target += 3; /* sibling, then reload both original blocks */
#endif
    /* Corrupt a byte in the checkpoint map or filesystem tree before open. */
    if (mode == 8 || mode == 9) media[(mode == 8 ? 1 : 66) * UMI26_BLOCK_SIZE + 123] ^= 1;
#endif
#else
    run.target = mode == 8 ? 3 : mode == 9 ? 5 : 7;
    umi26_fat_seed(media, mode);
#endif
#else
    run.target = mode == 7 ? 1 : ALL_REQUESTS;
    for (unsigned b = 0; b < UMI26_BLOCKS; ++b) {
        uint8_t *p = media + b * UMI26_BLOCK_SIZE;
        for (unsigned j = 0; j < UMI26_BLOCK_SIZE; ++j)
            p[j] = j < 4 ? (uint8_t)(b >> (8 * j)) : (uint8_t)(b * 71 + j - 4);
    }
#endif
    /* Only claim a vacant slot in the ARM64 user driver range. */
    for (int n = 8; n <= 15; ++n) {
        if (bdevsw_isfree(n) == n) {
            run.slot = bdevsw_add(n, &ops);
            break;
        }
    }
    if (run.slot >= 8 && run.slot <= 15) run.dev = makedev(run.slot, 0);
    if (!ready()) goto abort;
    run.flags |= 1;
    if (bdevsw_add(run.slot, &ops) != -1 || bdevsw_isfree(run.slot) != -1 || !ready()) goto abort;
    run.flags |= 2;
#ifdef UMI26_VOLUME_PROBE
    if (!volume_create()) goto abort;
    const struct bdevsw *entry = &bdevsw[major(volume.device)];
#else
    const struct bdevsw *entry = &bdevsw[major(run.dev)];
#endif
    if (entry->d_open(run.dev, FWRITE, S_IFBLK, NULL) != EROFS ||
        entry->d_open(run.dev, FREAD | FWRITE, S_IFBLK, NULL) != EROFS ||
        entry->d_open(run.dev + 1, FREAD, S_IFBLK, NULL) != ENXIO || run.opened) goto abort;
    run.flags |= 4;
    if (entry->d_open(run.dev, FREAD, S_IFBLK, NULL) ||
        entry->d_open(run.dev, FREAD, S_IFBLK, NULL) != EBUSY) goto abort;
    run.flags |= 8;
    if (!geometry(entry)) goto abort;
    run.flags |= 16;
#ifdef UMI26_ROOT_PROBE
    /* bdevvp owns the next read-only open during vfs_mountroot. */
    if (entry->d_close(run.dev, FREAD, S_IFBLK, NULL) || run.opened) goto abort;
#endif
#ifdef UMI26_VOLUME_PROBE
#ifdef UMI26_LARGE_TREE
    return mode == 2 ? UMI26_TREE_ROUNDS : 1;
#else
    return 1;
#endif
#else
    return run.target;
#endif
abort:
    fail(11);
    umi26_block_finish();
    return 0;
}

#ifndef UMI26_VOLUME_PROBE
__attribute__((noinline)) void
umi26_block_submit(unsigned i)
{
    if (!ready() || run.finished || !run.opened || i >= run.target ||
        i != run.sent || i != run.done || i != run.checks) {
        fail(14);
        return;
    }
    dev_t dev = run.dev;
    daddr64_t first = 0;
    uint32_t bytes = UMI26_BLOCK_SIZE, size = UMI26_DISK_BYTES;
    int flags = B_RAW | B_READ, error = 0;
    if (i < GOOD_REQUESTS) {
        unsigned n = i;
        while (n >= UMI26_BLOCKS - first) {
            n -= UMI26_BLOCKS - first;
            ++first;
        }
        bytes *= n + 1;
    } else {
        error = EINVAL;
        switch (i - GOOD_REQUESTS) {
        case 0: flags = B_RAW; error = EROFS; break;
        case 1: ++dev; error = ENXIO; break;
        case 2: first = UMI26_BLOCKS; break;
        case 3: first = UMI26_BLOCKS - 1; bytes *= 2; break;
        case 4: --bytes; break;
        case 5: size = bytes - 1; break;
        case 6: bytes = 0; break;
        case 7: first = -1; break;
        }
    }
    run.expected_error = error;
    run.expected_bytes = bytes;
    run.expected_offset = error ? 0 : (unsigned)first * UMI26_BLOCK_SIZE;
    memset(output, FILL, sizeof(output));
    memset(&request, 0, sizeof(request));
    request.b_lflags = BL_BUSY;
    request.b_dev = dev;
    buf_setflags(&request, flags);
    buf_setblkno(&request, first);
    buf_setsize(&request, size);
    buf_setcount(&request, bytes);
    buf_setdataptr(&request, (uintptr_t)(output + PAD));
    if (buf_setcallback(&request, umi26_block_done, &run)) {
        fail(15);
        return;
    }
    ++run.sent;
    bdevsw[major(buf_device(&request))].d_strategy(&request);
}

__attribute__((noinline)) void
umi26_block_check(unsigned i)
{
    if (i != run.checks || run.sent != i + 1 || run.done != run.sent ||
        run.strategies != run.sent || !(request.b_flags & B_DONE) ||
        !!(request.b_flags & B_ERROR) != !!run.expected_error ||
        buf_error(&request) != (int)run.expected_error ||
        buf_count(&request) != run.expected_bytes ||
        buf_resid(&request) != (run.expected_error ? run.expected_bytes : 0)) {
        fail(16);
        return;
    }
    unsigned length = run.expected_error ? 0 : run.expected_bytes;
    unsigned start = run.expected_offset / UMI26_BLOCK_SIZE;
    if (length && (start >= UMI26_BLOCKS || length > sizeof(media) - run.expected_offset ||
                   start * (2 * UMI26_BLOCKS + 1 - start) / 2 + length / UMI26_BLOCK_SIZE != i + 1)) {
        fail(17);
        return;
    }
    unsigned diff = 0;
    for (unsigned j = 0; j < sizeof(media); ++j) {
        unsigned b = j / UMI26_BLOCK_SIZE, pos = j % UMI26_BLOCK_SIZE;
        uint8_t expected = !pos ? b : pos < 4 ? 0 : (uint8_t)(b * 71 + pos - 4);
        diff |= media[j] ^ expected;
    }
    for (unsigned j = 0; j < sizeof(output); ++j) {
        unsigned offset = j - PAD;
        diff |= output[j] ^ (offset < length ? media[run.expected_offset + offset] : FILL);
    }
    if (diff) fail(18);
    else if (length) {
        run.bytes += length;
        ++run.good;
    } else ++run.rejected;
    ++run.checks;
    request.b_lflags = 0;
}

#endif

static void publish_line(const volatile void *p)
{
    __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(p) : "memory");
}

void umi26_block_finish(void)
{
    if (run.finished) return;
    run.finished = 1;
    if (run.sent == run.target && run.done == run.target && run.checks == run.target &&
        run.strategies == run.target && run.good + run.rejected == run.target) run.flags |= 32;
#ifdef UMI26_ROOT_PROBE
    /* Never detach a root device. The disposable VM owns it until poweroff. */
    if (ready() && run.opened && volume.checked && volume_lookup(1, NULL)) run.flags |= 64;
    if (root_finish()) run.flags |= 128;
#else
    if (ready() && run.opened && !bdevsw[run.slot].d_close(run.dev, FREAD, S_IFBLK, NULL) &&
        !run.opened) run.flags |= 64;
#ifdef UMI26_VOLUME_PROBE
    volume_remove();
#endif
    if (run.slot >= 8 && run.slot <= 15 && bdevsw_remove(run.slot, &ops) == run.slot &&
        bdevsw_isfree(run.slot) == run.slot) run.flags |= 128;
#endif
    if (run.flags != 255) fail(19);
#ifdef UMI26_VOLUME_PROBE
    volatile uint64_t *r = umi26_volume_result;
    r[1] = run.error ? run.error : volume.status;
    r[2] = run.flags;
    r[3] = run.strategies;
    r[4] = run.done;
    r[5] = run.bytes;
    r[6] = volume.length;
    r[7] = volume.sum;
#else
    volatile uint64_t *r = umi26_block_result;
    r[1] = run.error ? run.error : run.target == 1 ? 7 : 0;
    r[2] = run.flags;
    r[3] = run.strategies;
    r[4] = run.good;
    r[5] = run.rejected;
    r[6] = run.bytes;
    r[7] = run.done;
#endif
    for (unsigned j = 0; j < 8; j += 2) publish_line(r + j);
#ifdef UMI26_VOLUME_PROBE
#ifdef UMI26_ROOT_PROBE
    r[0] = 0x21544f4f52494d55ULL;
#else
    r[0] = 0x21534656494d55ULL;
#endif
#else
    r[0] = BLOCK_MAGIC;
#endif
    publish_line(r);
}
