/* Pure predicates shared with the host tests. Stages can be missed by
 * polling. They must not regress, and CPU_OFF alone proves nothing. */
#ifndef UMI26_M12_CHECK_H
#define UMI26_M12_CHECK_H
static int m12_progress_ok(unsigned previous, uint64_t current)
{
    return previous <= current && current <= 4;
}
static int m12_finished(uint64_t beat, uint64_t magic, uint32_t used,
                        uint64_t off, uint64_t ttep, uint64_t boot,
                        uint32_t irq, uint64_t count)
{
    return beat == 4 && magic == 0x214556494c554e58ULL && used == 64 && off == 7 &&
           !(ttep & 0x3fff) && ttep >= M12_TOP && ttep <= M12_LIMIT - 16384 &&
           ttep != boot && ttep != boot + 16384 && !irq && !count;
}
#endif
