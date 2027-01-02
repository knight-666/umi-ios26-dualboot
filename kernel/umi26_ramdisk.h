/* Offline prototype for a synthetic disk. The caller owns both
 * mapped buffers. No device lookup, physical address input or write path. */
#ifndef UMI26_RAMDISK_H
#define UMI26_RAMDISK_H
#include <stdint.h>
#define UMI26_BLOCK_SIZE 4096u
#ifdef UMI26_APFS_FIXTURE
#if !defined(UMI26_VOLUME_PROBE) || !defined(UMI26_QEMU_PAIRED)
#error "APFS test disk is virtual only"
#endif
#ifdef UMI26_ROOT_PROBE
#include <umi26_apfs_layout.h>
#endif
#ifdef UMI26_LARGE_TREE
#include "umi26_tree_blocks.h"
#define UMI26_BLOCKS 4522u
#define UMI26_STORED_BLOCKS UMI26_BLOCKS
#else
#define UMI26_BLOCKS 1024u
/* Omit the pinned fixtures' all-zero tails. */
#ifdef UMI26_INIT_PROBE
#define UMI26_STORED_BLOCKS 104u
#else
#define UMI26_STORED_BLOCKS 94u
#endif
#endif
#else
#define UMI26_BLOCKS 16u
#define UMI26_STORED_BLOCKS UMI26_BLOCKS
#endif
#define UMI26_DISK_BYTES (UMI26_BLOCKS * UMI26_BLOCK_SIZE)
#ifdef UMI26_LARGE_TREE
#define UMI26_STORED_BYTES UMI26_PACKED_BYTES
#else
#define UMI26_STORED_BYTES (UMI26_STORED_BLOCKS * UMI26_BLOCK_SIZE)
#endif
enum umi26_disk_op { UMI26_DISK_READ = 1 };

static int
umi26_ramdisk_transfer(const uint8_t *disk, uint64_t disk_size, unsigned operation,
                    uint64_t first, uint64_t count, uint8_t *dst, uint64_t capacity)
{
    if (!disk || !dst || disk_size != UMI26_STORED_BYTES || operation != UMI26_DISK_READ ||
        first >= UMI26_BLOCKS || !count || count > UMI26_BLOCKS - first) return 0;
    /* Check the entire request before copying even one byte. */
    uintptr_t src = (uintptr_t)disk, out = (uintptr_t)dst;
    uint64_t length = count * UMI26_BLOCK_SIZE;
    if (capacity < length || src > UINTPTR_MAX - disk_size || out > UINTPTR_MAX - length ||
        (out < src + disk_size && src < out + length)) return 0;
#ifdef UMI26_LARGE_TREE
    return count == 1 && umi26_tree_block(disk, UMI26_STORED_BYTES, (unsigned)first, dst);
#elif defined(UMI26_APFS_FIXTURE)
    uint64_t start = first * UMI26_BLOCK_SIZE;
    for (uint64_t i = 0; i < length; ++i)
        dst[i] = start + i < disk_size ? disk[start + i] : 0;
#else
    const uint8_t *begin = disk + first * UMI26_BLOCK_SIZE;
    for (uint64_t i = 0; i < length; ++i) dst[i] = begin[i];
#endif
    return 1;
}
#endif
