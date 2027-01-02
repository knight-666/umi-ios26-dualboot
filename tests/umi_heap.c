/* Early-boot scratch buffer test. Disposable QEMU virt build only. */
#if !defined(UMI26_QEMU_VIRT) || !defined(ARM64_BOARD_CONFIG_UMI)
#error "isolated UMI virt build required"
#endif
#include <libkern/libkern.h>
#include <kern/startup.h>
#include <kern/kalloc.h>
#include <libkern/img4/interface.h>
#include <libkern/amfi/amfi.h>
#include "umi26_trust_abi.h"

/* Completed allocations, checked bytes, completed frees, failure, interface. */
volatile uint32_t umi26_heap_counts[5];

__attribute__((noinline)) static void
umi26_heap_cycle(size_t length, unsigned seed)
{
    const size_t count = length + 1;
    uint8_t *buffer = kalloc_data(count, Z_WAITOK);
    if (!buffer) {
        umi26_heap_counts[3] = 1;
        return;
    }
    ++umi26_heap_counts[0];
    volatile uint8_t *p = buffer;
    for (size_t i = 0; i < length; ++i)
        p[i] = (uint8_t)(1 + ((i + seed) % 251));
    p[length] = 0;
    for (size_t i = 0; i < length; ++i) {
        if (p[i] != (uint8_t)(1 + ((i + seed) % 251))) {
            umi26_heap_counts[3] = 2;
            break;
        }
    }
    if (p[length]) umi26_heap_counts[3] = 3;
    if (!umi26_heap_counts[3]) umi26_heap_counts[1] += (uint32_t)count;
    kfree_data(buffer, count);
    ++umi26_heap_counts[2];
}

__attribute__((noinline)) static void
umi26_heap_probe(void)
{
    static const size_t lengths[] = { 0, 15, 255, 4095, 4096, 16383, 16384 };
    for (unsigned pass = 0; pass < 2; ++pass) {
        for (unsigned i = 0; i < sizeof(lengths) / sizeof(lengths[0]); ++i) {
            umi26_heap_cycle(lengths[i], i + pass);
            if (umi26_heap_counts[3]) return;
        }
    }
    umi26_heap_counts[4] = TRUST_CACHE_INTERFACE_VERSION;
}
STARTUP(EARLY_BOOT, STARTUP_RANK_MIDDLE + 1, umi26_heap_probe);
