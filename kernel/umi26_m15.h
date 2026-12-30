/* Each record has a single writer. The final 128-byte lane belongs to CPU 0.
 * No register contents are accepted from CPU 0, just an ordinal. */
volatile uint64_t umi26_m15_pulses[6][16] __attribute__((aligned(128)));
static volatile uint64_t m15_expected;

static bool
m15_publish_and_wait(unsigned n, uint64_t delta)
{
    volatile uint64_t *slot = umi26_m15_pulses[n - 1];
    volatile uint64_t *reply = umi26_m15_pulses[5];
    if (slot[0] || reply[0] != n - 1) return false;
    slot[1] = m14_start;
    slot[2] = m14_latency;
    slot[3] = m14_vector;
    slot[4] = m14_ctl;
    slot[5] = delta;
    slot[6] = umi26_irq_count;
    slot[7] = m14_calls;
    for (unsigned j = 0; j < 8; j += 2) m14_flush(slot + j);
    slot[0] = n;
    m14_flush(slot);
    uint64_t start = irq_ticks();
    for (unsigned i = 0; i < 1000000; ++i) {
        /* The reply line is never dirty on this CPU. */
        __asm__ volatile("dc ivac, %0\n\tdsb sy" :: "r"(reply) : "memory");
        uint64_t ack = reply[0];
        if (ack == n) return true;
        if (ack != n - 1 || irq_ticks() - start >= M14_LIMIT) break;
    }
    return false;
}

static unsigned
m15_series(cpu_data_t *cdp, uintptr_t frame, uint64_t before)
{
    uintptr_t bank = frame + 0x10000;
    for (unsigned n = 1; n <= 5; ++n) {
        if (!(M14_R(DAIF) & 128) || (M14_R(CNTV_CTL_EL0) & 1) ||
            !umi26_wait_clear(bank + 0x300, UMI26_PPI_BIT) ||
            !umi26_wait_clear(bank + 0x200, UMI26_PPI_BIT) || !m14_idle(bank) ||
            m14_calls != n - 1 || umi26_irq_count != n - 1 ||
            cdp->cpu_stat.timer_cnt != before + n - 1) return 23;
        m15_expected = n;
        /* The interrupt handler closed this gate on the preceding return. */
        M14_W(ICC_PMR_EL1, 0xb0);
        irq_sync();
        if (M14_R(ICC_PMR_EL1) <= 0xa0 ||
            (M14_R(ICC_HPPIR1_EL1) & 0xffffff) != 1023) return 23;
        m14_start = irq_ticks();
        M14_W(CNTV_CVAL_EL0, m14_start + M14_TICKS);
#ifdef UMI26_QEMU_PAIRED
        /* The firmware test can suppress a delivery, never fake one. */
        M14_W(CNTV_CTL_EL0, umi26_m15_sample[7] == n ? 3 : 1);
#else
        M14_W(CNTV_CTL_EL0, 1);
#endif
        __asm__ volatile("isb\n\tmsr DAIFClr, #2\n\tisb" ::: "memory");
        for (unsigned i = 0; i < 50000000 && m14_calls == n - 1; ++i) {
            if (irq_ticks() - m14_start >= M14_LIMIT) break;
        }
        __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
        M14_W(CNTV_CTL_EL0, 2);
        irq_sync();
        uint64_t delta = cdp->cpu_stat.timer_cnt - before;
        if (m14_calls != n || umi26_irq_count != n || delta != n ||
            (M14_R(CNTV_CTL_EL0) & 1) || M14_R(ICC_PMR_EL1) != 0 ||
            !umi26_wait_clear(bank + 0x300, UMI26_PPI_BIT) ||
            !umi26_wait_clear(bank + 0x200, UMI26_PPI_BIT)) return 23;
        if (!m15_publish_and_wait(n, delta)) return 25;
    }
    return 0;
}
