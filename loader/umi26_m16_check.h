/* No scheduler object pointers leave CPU 7. CPU 0 verifies the final
 * summary only after PSCI has confirmed shutdown twice. */
#ifndef UMI26_M16_CHECK_H
#define UMI26_M16_CHECK_H
static int m16_progress_ok(unsigned previous, uint64_t current)
{
    return previous <= current && current <= 6;
}

static int m16_finished(uint64_t beat, uint64_t magic, uint32_t used, uint64_t off,
                        uint64_t ttep, uint64_t boot, uint32_t irq, uint64_t count)
{
    return ((beat == 4 && irq == 0 && count == 0 && used == 64) ||
            (beat == 5 && irq == 5 && used == 80) ||
            (beat == 6 && irq == 5 && used == 128)) &&
           magic == 0x214556494c554e58ULL && off == 7 && !(ttep & 0x3fff) &&
           ttep >= M12_TOP && ttep <= M12_LIMIT - 16384 &&
           ttep != boot && ttep != boot + 16384;
}

static unsigned m16_decode(const uint64_t *r, unsigned stage, uint64_t count,
                           unsigned *completed)
{
    *completed = 0;
    if (r[0] != 0x2143533631494d55ULL || stage < 4 || stage > 6) return 15;
    if (r[1] == 24 && !r[6]) return 24;
    if (r[6] != 1) return 15;
    if (stage == 4)
        return r[1] == 22 && !count && !r[2] && !r[3] && !r[4] && !r[5] && !r[7] ? 22 : 15;
    if (stage != 6) return 15;
    if (r[1] == 26) return 26;
    if (r[1] || r[2] != 255 || !r[3] || r[3] > count || r[3] != r[5] ||
        r[4] < 960000 || r[4] >= 19200000 || r[7] != 1) return 15;
    *completed = 1;
    return 0;
}
#endif
