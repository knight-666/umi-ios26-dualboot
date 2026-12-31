/* Synthetic disk only. Worker A reads and worker B checks the result on
 * the same logical XNU processor. No firmware or block device is opened. */
#ifndef UMI26_DISK_PROBE_H
#define UMI26_DISK_PROBE_H
#if !defined(UMI26_DISK_PROBE) || !defined(UMI26_M18) || !defined(UMI26_QEMU_PAIRED)
#error "Synthetic worker disk requires the paired M18 QEMU probe"
#endif
#include "umi26_ramdisk.h"

#define DISK_VALID 136u
#define DISK_TRIALS 153u
#define DISK_PAD 64u
#define DISK_EMPTY 0xa5u
volatile uint64_t umi26_disk_result[8] __attribute__((aligned(128)));
static uint8_t disk_source[UMI26_DISK_BYTES] __attribute__((aligned(16384)));
static uint8_t disk_output[UMI26_DISK_BYTES + 2 * DISK_PAD] __attribute__((aligned(128)));
static struct umi26_disk_run {
    unsigned fault, status, failed, reads, checks, valid, rejected;
    unsigned pending, first, count;
    int accepted;
    uint64_t bytes;
} disk_run;

static void disk_error(unsigned code, unsigned trial)
{
    if (!disk_run.status) {
        disk_run.status = code;
        disk_run.failed = trial + 1;
    }
}

static void umi26_disk_init(unsigned fault)
{
    disk_run = (struct umi26_disk_run){ .fault = fault };
    for (unsigned j = 0; j < 8; ++j) umi26_disk_result[j] = 0;
    if (fault > 2) disk_error(3, 0);
    /* Same little-endian block numbers and pattern as test_umi_disk.py. */
    for (unsigned b = 0; b < UMI26_BLOCKS; ++b) {
        uint8_t *p = disk_source + b * UMI26_BLOCK_SIZE;
        for (unsigned j = 0; j < 4; ++j) p[j] = (uint8_t)(b >> (8 * j));
        for (unsigned j = 4; j < UMI26_BLOCK_SIZE; ++j)
            p[j] = (uint8_t)(71 * b + j - 4);
    }
}

__attribute__((noinline)) void
umi26_disk_read(unsigned i)
{
    ++disk_run.reads;
    if (i >= DISK_TRIALS || disk_run.pending || disk_run.reads != i + 1 ||
        disk_run.checks != i) {
        disk_error(3, i < DISK_TRIALS ? i : DISK_TRIALS);
        return;
    }
    uint8_t *src = disk_source, *dst = disk_output + DISK_PAD;
    uint64_t size = UMI26_DISK_BYTES, capacity = UMI26_BLOCK_SIZE, first = 0, count = 1;
    unsigned op = UMI26_DISK_READ;
    for (unsigned j = 0; j < sizeof(disk_output); ++j) disk_output[j] = DISK_EMPTY;
    if (i < DISK_VALID) {
        /* Enumerate by first block, then by increasing request length. */
        unsigned n = i;
        while (n >= UMI26_BLOCKS - first) {
            n -= UMI26_BLOCKS - first;
            ++first;
        }
        count += n;
        capacity *= count;
        disk_run.first = (unsigned)first;
        disk_run.count = (unsigned)count;
    } else {
        switch (i - DISK_VALID) {
        case 0: --size; break;
        case 1: ++size; break;
        case 2: op = 2; break; /* unsupported write */
        case 3: op = 0; break;
        case 4: count = 0; capacity = size; break;
        case 5: first = UMI26_BLOCKS; break;
        case 6: first = UMI26_BLOCKS - 1; count = 2; capacity = size; break;
        case 7: first = 3; count = 2; capacity = 2 * UMI26_BLOCK_SIZE - 1; break;
        case 8: first = UINT64_MAX; capacity = size; break;
        case 9: first = 1; count = UINT64_MAX; capacity = size; break;
        case 10: count = 1ULL << 52; capacity = size; break;
        case 11: dst = src; break;
        case 12: dst = src + size - 1; break;
        case 13: dst = 0; break;
        case 14: src = 0; break;
        case 15: dst = (uint8_t *)UINTPTR_MAX; break;
        case 16: src = (uint8_t *)UINTPTR_MAX; break;
        }
    }
    disk_run.accepted = umi26_ramdisk_transfer(src, size, op, first, count, dst, capacity);
    if (disk_run.fault == 1 && !i && disk_run.accepted) dst[0] ^= 1;
    /* Inject a false acknowledgement without ever performing a write. */
    if (disk_run.fault == 2 && op == 2) disk_run.accepted = 1;
    disk_run.pending = i + 1;
}

__attribute__((noinline)) void
umi26_disk_check(unsigned i)
{
    ++disk_run.checks;
    if (i >= DISK_TRIALS || disk_run.pending != i + 1 || disk_run.checks != i + 1 ||
        disk_run.reads != i + 1) {
        disk_error(3, i < DISK_TRIALS ? i : DISK_TRIALS);
        return;
    }
    disk_run.pending = 0;
    unsigned offset = 0, length = 0;
    if (i < DISK_VALID) {
        unsigned first = disk_run.first, count = disk_run.count;
        if (first >= UMI26_BLOCKS || !count || count > UMI26_BLOCKS - first ||
            first * (2 * UMI26_BLOCKS + 1 - first) / 2 + count - 1 != i) {
            disk_error(3, i);
            return;
        }
        offset = first * UMI26_BLOCK_SIZE;
        length = count * UMI26_BLOCK_SIZE;
    }
    /* Reconstruct source bytes from offsets; neither buffer is a trusted
     * reference. Include both guard regions and the entire unused tail. */
    unsigned diff = 0;
    for (unsigned j = 0; j < UMI26_DISK_BYTES; ++j) {
        unsigned block = j / UMI26_BLOCK_SIZE, pos = j % UMI26_BLOCK_SIZE;
        uint8_t expected = pos == 0 ? block : pos < 4 ? 0 : (uint8_t)(block * 71 + pos - 4);
        diff |= disk_source[j] ^ expected;
    }
    for (unsigned j = 0; j < sizeof(disk_output); ++j) {
        unsigned k = j - DISK_PAD;
        uint8_t expected = k < length ? disk_source[offset + k] : DISK_EMPTY;
        diff |= disk_output[j] ^ expected;
    }
    if (diff) disk_error(1, i);
    else if (!length && disk_run.accepted) disk_error(2, i);
    else if (length && disk_run.accepted != 1) disk_error(3, i);
    else if (!length) ++disk_run.rejected;
    else {
        ++disk_run.valid;
        disk_run.bytes += length;
    }
}

static void umi26_disk_finish(void)
{
    if (disk_run.pending || disk_run.reads != DISK_TRIALS || disk_run.checks != DISK_TRIALS ||
        disk_run.valid != DISK_VALID || disk_run.rejected != DISK_TRIALS - DISK_VALID ||
        disk_run.bytes != 816ULL * UMI26_BLOCK_SIZE)
        disk_error(3, disk_run.checks < DISK_TRIALS ? disk_run.checks : DISK_TRIALS - 1);
    volatile uint64_t *r = umi26_disk_result;
    r[1] = disk_run.status;
    r[2] = disk_run.valid;
    r[3] = disk_run.rejected;
    r[4] = disk_run.bytes;
    r[5] = disk_run.reads;
    r[6] = disk_run.checks;
    r[7] = disk_run.failed;
    for (unsigned j = 0; j < 8; j += 2) m16_flush(r + j);
    r[0] = 0x214b534944494d55ULL;
    m16_flush(r);
}
#endif
