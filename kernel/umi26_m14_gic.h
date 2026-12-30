/* M14 only. The caller owns CPU 7, masks IRQs, and stops the virtual
 * timer before restoring its local PPI. No distributor writes, no pending
 * or active clears. A line that does not quiesce is a failed restore. */
#ifndef UMI26_M14_GIC_H
#define UMI26_M14_GIC_H

struct m14_bank {
    uintptr_t frame;
    uint8_t priority;
    bool enabled, touched;
#ifdef UMI26_QEMU_PAIRED
    bool asleep, changed_group;
#endif
};

static uint8_t
m14_priority(uintptr_t bank)
{
    uint32_t word = irq_read32(bank + 0x400 + (UMI26_VTIMER & ~3u));
    return (uint8_t)(word >> (8 * (UMI26_VTIMER & 3u)));
}

static bool
m14_enable_line(uintptr_t frame, bool enable)
{
    uintptr_t bank = frame + 0x10000;
    irq_write32(bank + (enable ? 0x100 : 0x180), UMI26_PPI_BIT);
    irq_sync();
    return umi26_wait_clear(frame, 8) &&
           !!(irq_read32(bank + 0x100) & UMI26_PPI_BIT) == enable;
}

static bool
m14_idle(uintptr_t bank)
{
    uint32_t enabled = irq_read32(bank + 0x100);
    return !(irq_read32(bank + 0x300) & UMI26_PPI_BIT) &&
           !(irq_read32(bank + 0x200) & (enabled | UMI26_PPI_BIT));
}

static bool
m14_prepare(struct m14_bank *s, uintptr_t frame)
{
    if (!frame || s->frame || (irq_read64(frame + 8) >> 32) != UMI26_AFFINITY)
        return false;
    s->frame = frame;
    uintptr_t bank = frame + 0x10000;
    uint32_t wake = irq_read32(frame + 0x14);
#ifdef UMI26_QEMU_PAIRED
    /* Only the single-security-state virtual machine may change WAKER
     * and IGROUPR0. Never rely on an NS read of either to prove access. */
    if ((wake & 6) == 6) {
        s->asleep = true;
        irq_write32(frame + 0x14, wake & ~2u);
        irq_sync();
        if (!umi26_wait_clear(frame + 0x14, 6)) return false;
    } else
#endif
    if (wake & 6) return false;
    if (!umi26_wait_clear(frame, 8) || !m14_idle(bank)) return false;
    s->priority = m14_priority(bank);
    s->enabled = !!(irq_read32(bank + 0x100) & UMI26_PPI_BIT);
    s->touched = true;
    if (s->enabled && !m14_enable_line(frame, false)) return false;
#ifdef UMI26_QEMU_PAIRED
    uint32_t group = irq_read32(bank + 0x80);
    if (!(group & UMI26_PPI_BIT)) {
        s->changed_group = true;
        irq_write32(bank + 0x80, group | UMI26_PPI_BIT);
        irq_sync();
        if (!(irq_read32(bank + 0x80) & UMI26_PPI_BIT)) return false;
    }
#endif
    irq_write8(bank + 0x400 + UMI26_VTIMER, 0xa0);
    irq_sync();
    return m14_priority(bank) == 0xa0 && m14_enable_line(frame, true) &&
           m14_idle(bank);
}

static bool
m14_restore(struct m14_bank *s)
{
    uintptr_t frame = s->frame, bank = frame + 0x10000;
    if (!frame) return true;
    if (s->touched) {
        if (!m14_enable_line(frame, false) ||
            !umi26_wait_clear(bank + 0x300, UMI26_PPI_BIT) ||
            !umi26_wait_clear(bank + 0x200, UMI26_PPI_BIT)) return false;
        irq_write8(bank + 0x400 + UMI26_VTIMER, s->priority);
        irq_sync();
        if (m14_priority(bank) != s->priority) return false;
#ifdef UMI26_QEMU_PAIRED
        if (s->changed_group) {
            uint32_t group = irq_read32(bank + 0x80);
            irq_write32(bank + 0x80, group & ~UMI26_PPI_BIT);
            irq_sync();
            if (irq_read32(bank + 0x80) & UMI26_PPI_BIT) return false;
        }
#endif
        if (s->enabled && !m14_enable_line(frame, true)) return false;
        if (!!(irq_read32(bank + 0x100) & UMI26_PPI_BIT) != s->enabled)
            return false;
    }
#ifdef UMI26_QEMU_PAIRED
    /* Caller has disabled both CPU interface groups before re-sleep. */
    if (s->asleep) {
        uint32_t wake = irq_read32(frame + 0x14);
        if ((wake & 6) == 6) return true;
        if (wake & 6) return false;
        irq_write32(frame + 0x14, wake | 2u);
        irq_sync();
        uint64_t start = irq_ticks();
        for (unsigned i = 0; i < 1000000; ++i) {
            if ((irq_read32(frame + 0x14) & 6) == 6) return true;
            if (irq_ticks() - start >= 1920000) break;
        }
        return false;
    }
#endif
    return !s->touched || !(irq_read32(frame + 0x14) & 6);
}
#endif
