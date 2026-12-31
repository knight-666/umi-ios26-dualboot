/* Single logical CPU. The UMI firmware retains the shared distributor. */
#ifndef UMI26_IRQ_H
#define UMI26_IRQ_H
#define UMI26_VTIMER 27u
#define UMI26_PPI_BIT (1u << UMI26_VTIMER)
#define UMI26_GICD_READY 0x12u
#define UMI26_RD_BYTES 0x100000u
#define UMI26_FRAME 0x20000u

/* Read GICR_TYPER at a frame offset. Never assume frame order follows MPIDR. */
static bool
umi26_find_frame(uintptr_t base, uint32_t affinity, uintptr_t *result)
{
    for (uint32_t offset = 0; offset < UMI26_RD_BYTES; ) {
        uint64_t id = irq_read64(base + offset + 8);
        if (id == UINT64_MAX)
            return false;
        if ((uint32_t)(id >> 32) == affinity) {
            *result = base + offset;
            return true;
        }
        if (id & 16) break;
        offset += (id & 2) ? 2 * UMI26_FRAME : UMI26_FRAME;
    }
    return false;
}

/* A stopped counter must not turn a failed wake-up into an infinite spin. */
static bool
umi26_wait_clear(uintptr_t address, uint32_t mask)
{
    uint64_t start = irq_ticks();
    for (unsigned i = 0; i < 1000000; ++i) {
        if (!(irq_read32(address) & mask)) return true;
        if (irq_ticks() - start >= 1920000) break;
    }
    return false;
}

#if !defined(UMI26_M14) && !defined(UMI26_M15) && !defined(UMI26_M16) && !defined(UMI26_M17) && !defined(UMI26_M18)
static bool
umi26_enable_timer(uintptr_t frame)
{
    const uintptr_t wake = frame + 0x14, bank = frame + 0x10000;
    const uint32_t timer = UMI26_PPI_BIT;
    uint32_t state = irq_read32(wake);
    if (state & 2) {
        irq_write32(wake, state & ~2u);
        irq_sync();
    }
    if (!umi26_wait_clear(wake, 6) || !umi26_wait_clear(frame, 8) ||
        (irq_read32(bank + 0x300) & timer))
        return false;
    /* Only the virtual timer. Leave other PPIs, SGIs and all SPIs alone. */
    irq_write32(bank + 0x180, timer);
    irq_sync();
    if (!umi26_wait_clear(frame, 8)) return false;
    irq_write32(bank + 0x80, irq_read32(bank + 0x80) | timer);
    irq_write8(bank + 0x400 + UMI26_VTIMER, 0xa0);
    irq_write32(bank + 0x280, timer);
    irq_sync();
    if (!(irq_read32(bank + 0x80) & timer)) return false;
    irq_write32(bank + 0x100, timer);
    irq_sync();
    return umi26_wait_clear(frame, 8) && (irq_read32(bank + 0x100) & timer);
}
#endif /* ordinary IRQ setup */
#endif
