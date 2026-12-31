#include "../kernel/umi26_ramdisk.h"

/* No host runtime required. Also executed as bare ARM64 instructions. */
int transfer(const uint8_t *disk, uint64_t size, unsigned op,
             uint64_t first, uint64_t count, uint8_t *out, uint64_t capacity)
{
    return umi26_ramdisk_transfer(disk, size, op, first, count, out, capacity);
}
