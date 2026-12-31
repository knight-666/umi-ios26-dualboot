/* CPU 0 independently checks the order, deadlines and complete time span.
 * Keep all measurements in ticks until encoding the USB report. */
#ifndef UMI26_M18_CHECK_H
#define UMI26_M18_CHECK_H
#define M18_TOTAL 600u
#define M18_RATE 19200000ULL
#ifdef M18_SHORT
#ifndef UMI26_M12_VIRT
#error "Only the virtual machine can shorten M18"
#endif
#define M18_STEP (M18_RATE / 40)
#else
#define M18_STEP (M18_RATE / 4)
#endif
#ifdef UMI26_VOLUME_PROBE
#if !defined(UMI26_M12_VIRT) || !defined(M18_SHORT)
#error "FAT timing applies only to the short virtual volume trial"
#endif
#define M18_INITIAL_STEP (M18_RATE / 4)
#else
#define M18_INITIAL_STEP M18_STEP
#endif
#define M18_MINIMUM (2 * M18_INITIAL_STEP + (M18_TOTAL - 1) * 2 * M18_STEP)
#define M18_BUDGET (M18_MINIMUM + 30 * M18_RATE)

struct m18_stats {
    uint64_t first, end, irq, switches, max_late;
    unsigned accepted;
};

static int m18_accept(struct m18_stats *s, const uint64_t *r, unsigned index,
                      uint64_t started, uint64_t now)
{
    uint64_t step = index ? M18_STEP : M18_INITIAL_STEP;
    uint64_t order = index & 1 ? 0x21 : 0x12;
    uint64_t switches = r[7] & 0xffffffffULL;
    if (index != s->accepted || index >= M18_TOTAL || r[0] != index + 1 ||
        r[1] < started || r[1] > now || (index && r[1] < s->end) ||
        r[2] < step || r[2] >= 2 * step ||
        r[3] < 2 * step || r[3] > r[4] || r[4] >= 2 * M18_RATE ||
        r[4] > now - r[1] || !r[5] || r[5] != r[6] ||
        r[5] > 0xffffffffULL - s->irq || r[7] >> 32 != order ||
        !switches || switches > 0xffffffffULL - s->switches) return 0;
    s->accepted++;
    if (!index) s->first = r[1];
    s->end = r[1] + r[4];
    s->irq += r[5];
    s->switches += switches;
    if (s->max_late < r[2] - step) s->max_late = r[2] - step;
    if (s->max_late < r[3] - 2 * step) s->max_late = r[3] - 2 * step;
    return 1;
}

static unsigned m18_result(const struct m18_stats *s, const uint64_t *r, unsigned stage,
                           unsigned rounds, uint64_t irq, uint64_t monitored)
{
    if (r[0] != 0x2143533831494d55ULL || stage < 4 || stage > 6) return 15;
    if (r[1] == 24 && !r[6]) return 24;
    if (r[6] != 1) return 15;
    if (stage == 4)
        return r[1] == 22 && !rounds && !irq && !r[2] && !r[3] && !r[4] && !r[5] && !r[7] ? 22 : 15;
    if (stage != 6 || r[1] == 15) return 15;
    if (rounds != s->accepted || rounds > M18_TOTAL || rounds != r[5] ||
        s->irq != r[3] || s->irq > irq || s->irq < rounds || s->switches < rounds ||
        s->end < s->first || s->end - s->first != r[4] || r[4] > monitored) return 27;
    if (rounds < M18_TOTAL && (r[1] == 26 || r[1] == 28)) return (unsigned)r[1];
    if (rounds != M18_TOTAL || r[1] || r[2] != 255 || r[7] != 2 * rounds ||
        r[4] < M18_MINIMUM || r[4] >= M18_MINIMUM + 25 * M18_RATE ||
        monitored >= M18_BUDGET) return 27;
    return 0;
}

static int m18_expired(uint64_t start, uint64_t progress, uint64_t now)
{
    return now - start >= M18_BUDGET || now - progress >= 5 * M18_RATE;
}
#endif
