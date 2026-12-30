/* CPU 0 validates immutable records in order, then acknowledges each one.
 * Never infer that a pulse happened just because the final counter is high. */
#ifndef UMI26_M15_CHECK_H
#define UMI26_M15_CHECK_H
static int m15_record(const uint64_t *slot, unsigned n, uint64_t last_end)
{
    return n && n <= 5 && slot[0] == n && slot[1] >= last_end &&
           slot[2] >= 192000 && slot[2] < 19200000 && slot[1] <= ~0ULL - slot[2] &&
           slot[3] == 27 && slot[4] == 5 && slot[5] == n && slot[6] == n && slot[7] == n;
}

static unsigned m15_decode(const uint64_t *r, unsigned stage, uint64_t count,
                           unsigned seen, uint64_t ack, uint64_t last_latency)
{
    if (r[0] != 0x2149523531494d55ULL || (stage != 4 && stage != 5)) return 15;
    if (r[1] == 24 && !r[6]) return 24;
    if (r[6] != 1) return 15;
    if (stage == 4)
        return r[1] == 22 && !count && !seen && !ack && !r[2] && !r[3] &&
               !r[4] && !r[5] && !r[7] ? 22 : 15;
    if (seen > 5 || ack != seen || r[1] == 25) return 25;
    if (r[1] == 23) return 23;
    if (r[1] || r[2] != 27 || r[3] != 5 || r[4] < 192000 || r[4] >= 19200000 ||
        count != 5 || r[5] != 5 || r[7] != 5) return 15;
    return seen == 5 && r[4] == last_latency ? 0 : 25;
}
#endif
