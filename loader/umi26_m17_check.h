/* Independent checks on CPU 0. A slot is committed by publishing its
 * sequence number last. The kernel never writes an accepted slot again. */
#ifndef UMI26_M17_CHECK_H
#define UMI26_M17_CHECK_H
#define M17_TOTAL 600u
#define M17_RATE 19200000ULL
#if defined(M17_SOAK) && defined(UMI26_M12_VIRT)
#define M17_SCALE 5u
#else
#define M17_SCALE 1u
#endif
#define M17_MINIMUM (M17_RATE * 60 * M17_SCALE)
#define M17_BUDGET (M17_MINIMUM + 30 * M17_RATE)

struct m17_stats {
    uint64_t first, end, irq, switches, last_switch, max_late;
    unsigned accepted;
};

static int m17_accept(struct m17_stats *s, const uint64_t *r, unsigned index,
                      uint64_t started, uint64_t now)
{
    uint64_t requested = (1 + index % 3) * (M17_RATE / 20) * M17_SCALE;
    if (index != s->accepted || index >= M17_TOTAL || r[0] != index + 1 || r[1] < started ||
        r[1] > now || r[2] < requested || r[3] < r[2] ||
        r[3] >= 2 * M17_RATE || r[3] > now - r[1] ||
        !r[4] || r[4] != r[5] || r[4] > 0xffffffffULL ||
        (index && (r[1] < s->end || r[6] < s->last_switch)) ||
        r[7] <= r[6] || r[7] > 0xffffffffULL) return 0;
    s->accepted++;
    if (!index) s->first = r[1];
    s->end = r[1] + r[3];
    s->irq += r[4];
    s->switches += r[7] - r[6];
    s->last_switch = r[7];
    if (s->max_late < r[2] - requested) s->max_late = r[2] - requested;
    return 1;
}

static unsigned m17_result(const struct m17_stats *s, const uint64_t *r, unsigned stage,
                           unsigned rounds, uint64_t irq, uint64_t monitored)
{
    if (r[0] != 0x2143533731494d55ULL || stage < 4 || stage > 6) return 15;
    if (r[1] == 24 && !r[6]) return 24;
    if (r[6] != 1) return 15;
    if (stage == 4)
        return r[1] == 22 && !rounds && !irq && !r[2] && !r[3] && !r[4] && !r[5] && !r[7] ? 22 : 15;
    if (stage != 6 || r[1] == 15) return 15;
    if (rounds != s->accepted || rounds > M17_TOTAL || rounds != r[5] || s->irq != r[3] || s->irq > irq ||
        s->end < s->first || s->end - s->first != r[4] || r[4] > monitored ||
        s->switches < rounds) return 27;
    if (rounds < M17_TOTAL && (r[1] == 26 || r[1] == 28)) return (unsigned)r[1];
    if (rounds != M17_TOTAL || r[1] || r[2] != 255 || r[7] != rounds ||
        s->irq < rounds || r[4] < M17_MINIMUM || r[4] >= M17_MINIMUM + 25 * M17_RATE ||
        monitored >= M17_BUDGET) return 27;
    return 0;
}

static int m17_expired(uint64_t start, uint64_t progress, uint64_t now)
{
    return now - start >= M17_BUDGET || now - progress >= 5 * M17_RATE;
}
#endif
