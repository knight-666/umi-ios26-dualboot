/* RAM menu only. Read a UEFI snapshot without claiming pages or changing
 * CPU state. The values describe the core running the loader, not XNU. */
#ifndef UMI26_OBSERVE_H
#define UMI26_OBSERVE_H

#define UMI26_UNKNOWN 0xffffffffu
struct umi26_observation {
    unsigned core, level, granule, mib;
};
static struct umi26_observation umi26_snapshot;

static unsigned
umi26_span_mib(uint64_t lo, uint64_t hi)
{
    const uint64_t align = 0x2000000ULL;
    if (hi <= lo || lo > ~(uint64_t)0 - (align - 1)) return 0;
    lo = (lo + align - 1) & ~(align - 1);
    hi &= ~(align - 1);
    if (hi <= lo || !lo) return 0;
    uint64_t span = hi - lo;
    return (unsigned)((span > UMI26_MAX_WINDOW ? UMI26_MAX_WINDOW : span) >> 20);
}

static unsigned
umi26_observe_memory(void)
{
    static _Alignas(8) uint8_t map[65536];
    uint64_t size = sizeof(map), key = 0, stride = 0;
    uint32_t version = 0;
    if (EFI_ERROR(BS->get_memory_map(&size, map, &key, &stride, &version)) ||
        version != 1 || !size || size > sizeof(map) || stride < sizeof(efi_memory_descriptor) ||
        (stride & 7) || size % stride)
        return UMI26_UNKNOWN;
    unsigned best = 0;
    for (uint64_t off = 0; off < size; off += stride) {
        efi_memory_descriptor d;
        memcpy(&d, map + off, sizeof(d));
        if (d.type != EfiConventionalMemory) continue;
        uint64_t lo = d.phys_start;
        if ((lo & 4095) || !d.pages || d.pages > ((~(uint64_t)0 - lo) >> 12))
            return UMI26_UNKNOWN;
        const uint64_t hi = lo + (d.pages << 12);
        /* Keep the two known reservations out of the estimate. Never merge
         * descriptors, allocate a candidate or display physical addresses. */
        const uint64_t starts[] = {UMI26_DISPLAY_BASE, UMI26_PAYLOAD_BASE};
        const uint64_t lengths[] = {UMI26_DISPLAY_BYTES, UMI26_PAYLOAD_BYTES};
        for (unsigned i = 0; i < 2; ++i) {
            if (lo >= starts[i] + lengths[i] || hi <= starts[i]) continue;
            unsigned left = umi26_span_mib(lo, starts[i]);
            if (left > best) best = left;
            lo = starts[i] + lengths[i];
        }
        unsigned right = umi26_span_mib(lo, hi);
        if (right > best) best = right;
    }
    return best;
}

static struct umi26_observation
umi26_observe(void)
{
    uint64_t affinity = READ_SYSREG(MPIDR_EL1) & 0xff00ffffffULL;
    unsigned level = (unsigned)((READ_SYSREG(CurrentEL) >> 2) & 3);
    unsigned granule = (unsigned)((READ_SYSREG(ID_AA64MMFR0_EL1) >> 20) & 15);
    struct umi26_observation result = {
        (!(affinity & 255) && (affinity >> 8) < 8) ? (unsigned)(affinity >> 8) : UMI26_UNKNOWN,
        level ? level : UMI26_UNKNOWN,
        granule <= 2 ? granule : UMI26_UNKNOWN,
        umi26_observe_memory()
    };
    return result;
}
#endif
