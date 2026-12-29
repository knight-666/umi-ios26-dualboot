/* Shared by the pinned UMI RAM loader and the diagnostic XNU board code.
 * All addresses are numbers here. Never dereference a proposed tree. */
#ifndef UMI26_LAYOUT_H
#define UMI26_LAYOUT_H
#define UMI26_LOG_BYTES 0x100000ULL
#define UMI26_MAX_WINDOW 0x1f0000000ULL
#define UMI26_DISPLAY_BASE 0x9c000000ULL
#define UMI26_DISPLAY_BYTES 0x02400000ULL
#define UMI26_PAYLOAD_BASE 0xf0000000ULL
#define UMI26_PAYLOAD_BYTES 0x04000000ULL
#define UMI26_VIRT_BASE 0xfffffff004000000ULL
#define UMI26_PAGE_BYTES 0x4000ULL
#define UMI26_DT_BYTES 0x10000ULL
#if defined(UMI26_QEMU_VIRT) && defined(UMI26_QEMU_PAIRED)
#error "Choose one QEMU diagnostic"
#endif
#ifdef UMI26_QEMU_PAIRED
#define UMI26_PSCI_METHOD "hvc"
#define UMI26_BOOT_CPU 7u
#define UMI26_AFFINITY 7u
#define UMI26_GIC_DIST 0x08000000ULL
#define UMI26_GIC_RD 0x080a0000ULL
#elif defined(UMI26_QEMU_VIRT)
#define UMI26_PSCI_METHOD "smc"
#define UMI26_BOOT_CPU 0u
#define UMI26_AFFINITY 0u
#define UMI26_GIC_DIST 0x08000000ULL
#define UMI26_GIC_RD 0x080a0000ULL
#else
#define UMI26_PSCI_METHOD "smc"
#define UMI26_BOOT_CPU 7u
#define UMI26_AFFINITY 0x700u
#define UMI26_GIC_DIST 0x17a00000ULL
#define UMI26_GIC_RD 0x17a60000ULL
#endif

/* The loader selects one 32 MiB-aligned region, including a log tail.
 * top is just past the boot arguments. Leave 64 MiB for early allocation. */
static inline int
umi26_window_ok(uint64_t base, uint64_t size, uint64_t top)
{
    const uint64_t reserve = UMI26_LOG_BYTES + 0x4000000ULL;
    if (!base || ((base | size) & 0x1ffffffULL) || (top & (UMI26_PAGE_BYTES - 1)) ||
        size < reserve || size > UMI26_MAX_WINDOW || base > ~(uint64_t)0 - size ||
        top <= base || top - base > size - reserve ||
        top - base < UMI26_DT_BYTES + UMI26_PAGE_BYTES)
        return 0;
    if (base < UMI26_PAYLOAD_BASE + UMI26_PAYLOAD_BYTES && base + size > UMI26_PAYLOAD_BASE)
        return 0;
    if (base < UMI26_DISPLAY_BASE + UMI26_DISPLAY_BYTES && base + size > UMI26_DISPLAY_BASE)
        return 0;
    return 1;
}

/* boot_args.memSize excludes the log. The virtual tree must start exactly
 * one 64 KiB tree slot and one 16 KiB argument page below the first free byte. */
static inline int
umi26_layout_ok(uint64_t base, uint64_t usable, uint64_t top, uint64_t virt,
                uint64_t tree, uint64_t length)
{
    if (usable > UMI26_MAX_WINDOW - UMI26_LOG_BYTES ||
        !umi26_window_ok(base, usable + UMI26_LOG_BYTES, top) ||
        virt != UMI26_VIRT_BASE || tree < virt ||
        length < 8 || length > UMI26_DT_BYTES || (length & 3))
        return 0;
    return tree - virt == top - base - UMI26_PAGE_BYTES - UMI26_DT_BYTES;
}
#endif
