/* UEFI reservation diagnostic. Never access the candidate through a pointer.
 * Limit this test to the smaller window already exercised by the paired guest. */
#ifndef UMI26_MEMORY_H
#define UMI26_MEMORY_H
#include "umi26_layout.h"
#define UMI26_TRIAL_BASE 0x100000000ULL
#define UMI26_TRIAL_SIZE 0x80000000ULL
#define UMI26_TRIAL_PAGES (UMI26_TRIAL_SIZE >> 12)
enum umi26_memory_status {
    M7_OK, M7_MAP, M7_UNAVAILABLE, M7_ALLOC, M7_ADDRESS, M7_OWNER,
    M7_FREE, M7_RESTORE, M7_NOT_RUN
};

/* Require one unambiguous descriptor for the entire fixed window. Never
 * combine adjacent regions or fall back to memory below 4 GiB. */
static enum umi26_memory_status
#if defined(UMI26_HEARTBEAT) || defined(UMI26_M12)
umi26_region_owner(efi_boot_services *bs, uint32_t owner, uint64_t base, uint64_t length)
{
    if (base < UMI26_TRIAL_BASE || !length || length > UMI26_TRIAL_SIZE ||
        base - UMI26_TRIAL_BASE > UMI26_TRIAL_SIZE - length) return M7_MAP;
#else
umi26_memory_owner(efi_boot_services *bs, uint32_t owner)
{
    const uint64_t base = UMI26_TRIAL_BASE, length = UMI26_TRIAL_SIZE;
#endif
    static _Alignas(8) uint8_t storage[65536];
    uint64_t size = sizeof(storage), key = 0, stride = 0;
    uint32_t version = 0;
    if (bs->get_memory_map(&size, storage, &key, &stride, &version) ||
        version != 1 || !size || size > sizeof(storage) ||
        stride < sizeof(efi_memory_descriptor) || (stride & 7) || size % stride)
        return M7_MAP;
    unsigned found = 0;
    const uint64_t end = base + length;
    for (uint64_t off = 0; off < size; off += stride) {
        efi_memory_descriptor d;
        __builtin_memcpy(&d, storage + off, sizeof(d));
        uint64_t lo = d.phys_start;
        if ((lo & 4095) || !d.pages || d.pages > ((~(uint64_t)0 - lo) >> 12))
            return M7_MAP;
        uint64_t hi = lo + (d.pages << 12);
        if (lo >= end || hi <= base) continue;
        if (found || d.type != owner || (d.attribute & (1ULL << 63)) ||
#if defined(UMI26_HEARTBEAT) || defined(UMI26_M12)
            (owner == 1 && (d.attribute & 0x4000ULL)) || /* EFI_MEMORY_XP */
#endif
            lo > base || hi < end)
            return M7_UNAVAILABLE;
        found = 1;
    }
    return found ? M7_OK : M7_UNAVAILABLE;
}

#if defined(UMI26_HEARTBEAT) || defined(UMI26_M12)
static enum umi26_memory_status
umi26_memory_owner(efi_boot_services *bs, uint32_t owner)
{
    return umi26_region_owner(bs, owner, UMI26_TRIAL_BASE, UMI26_TRIAL_SIZE);
}
#endif

static enum umi26_memory_status
umi26_memory_test(efi_boot_services *bs)
{
    if (!bs || !bs->get_memory_map || !bs->allocate_pages || !bs->free_pages ||
        !umi26_window_ok(UMI26_TRIAL_BASE, UMI26_TRIAL_SIZE, UMI26_TRIAL_BASE + 0x4000000))
        return M7_MAP;
    enum umi26_memory_status initial = umi26_memory_owner(bs, EfiConventionalMemory);
    if (initial != M7_OK) return initial;
    uint64_t address = UMI26_TRIAL_BASE;
    if (bs->allocate_pages(AllocateAddress, EfiLoaderData, UMI26_TRIAL_PAGES, &address))
        return M7_ALLOC;
    /* A broken AllocateAddress contract cannot authorize freeing an arbitrary range. */
    if (address != UMI26_TRIAL_BASE) return M7_ADDRESS;
    enum umi26_memory_status claimed = umi26_memory_owner(bs, EfiLoaderData);
    if (bs->free_pages(address, UMI26_TRIAL_PAGES)) return M7_FREE;
    if (umi26_memory_owner(bs, EfiConventionalMemory) != M7_OK) return M7_RESTORE;
    return claimed == M7_OK ? M7_OK : M7_OWNER;
}
#endif
