/* M13. No writes to GIC frames or timer registers. Slot 0 is a commit
 * marker. Missing mappings or a missing frame still produce a report. */
#ifndef UMI26_M13_H
#define UMI26_M13_H
#define UMI26_M13_MAGIC 0x2144523331494d55ULL
#define M13_RD_BYTES 0x100000u
#define M13_STRIDE 0x20000u
#define M13_TICK_LIMIT 4096u

static uint64_t
m13_counter_delta(void)
{
    uint64_t start = m13_count();
    for (unsigned i = 0; i < M13_TICK_LIMIT; ++i) {
        uint64_t now = m13_count();
        if (now != start) return now > start ? now - start : 0;
    }
    return 0;
}

static void
m13_snapshot(volatile uint64_t *sample, uintptr_t dist, uintptr_t rd, uint32_t affinity)
{
    sample[1] = dist ? irq_read32(dist) : UINT64_MAX;
    sample[2] = sample[3] = sample[4] = UINT64_MAX;
    /* Each frame contains a 64-bit TYPER. A VLPIS frame occupies twice
     * the usual space. Do not probe beyond Last or outside the DT window. */
    for (uint32_t offset = 0; rd && offset < M13_RD_BYTES; ) {
        uint64_t typer = irq_read64(rd + offset + 8);
        if (typer == UINT64_MAX) break;
        if ((uint32_t)(typer >> 32) == affinity) {
            sample[2] = typer;
            sample[3] = offset;
            sample[4] = irq_read32(rd + offset + 0x14);
            break;
        }
        if (typer & 16) break;
        offset += (typer & 2) ? M13_STRIDE * 2 : M13_STRIDE;
    }
    sample[5] = m13_sre();
    sample[6] = m13_timer();
    sample[7] = m13_counter_delta();
    /* Cover the full 64 bytes even on CPUs with small data cache lines. */
    for (unsigned i = 0; i < 8; i += 2) m13_publish(sample + i);
    sample[0] = UMI26_M13_MAGIC;
    m13_publish(sample);
}
#endif
