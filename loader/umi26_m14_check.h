/* Core 0 only trusts a final record after observing CPU_OFF twice. */
#ifndef UMI26_M14_CHECK_H
#define UMI26_M14_CHECK_H
static int m14_progress_ok(unsigned previous, uint64_t current)
{
    return previous <= current && current <= 5;
}
static int m14_finished(uint64_t beat, uint64_t magic, uint32_t used,
                        uint64_t off, uint64_t ttep, uint64_t boot,
                        uint32_t irq, uint64_t count)
{
    return ((beat == 4 && irq == 0 && count == 0) || (beat == 5 && irq == 5)) &&
           magic == 0x214556494c554e58ULL && used == beat * 16 && off == 7 &&
           !(ttep & 0x3fff) && ttep >= M12_TOP && ttep <= M12_LIMIT - 16384 &&
           ttep != boot && ttep != boot + 16384;
}

static unsigned m14_decode(const uint64_t *r, unsigned stage, uint64_t count)
{
    if (r[0] != 0x2149523431494d55ULL || (stage != 4 && stage != 5))
        return 15;
    if (r[1] == 24 && r[6] == 0) return 24;
    if (r[6] != 1) return 15;
    if (stage == 4)
        return r[1] == 22 && !count && !r[2] && !r[3] && !r[4] && !r[5] && !r[7] ? 22 : 15;
    if (r[1] == 23) return 23;
    /* IRQ 27 arrived after the programmed deadline, unmasked, with ISTATUS.
     * Independent counters: callback, XNU timer accounting, interrupt entry. */
    return !r[1] && r[2] == 27 && r[3] == 5 && r[4] >= 192000 && r[4] < 19200000 &&
           r[5] == 1 && r[7] == 1 && count == 1 ? 0 : 15;
}
#endif
