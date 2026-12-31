#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "../loader/umi26_m18_check.h"

static void reject(struct m18_stats *s, uint64_t *r, unsigned i, unsigned slot, uint64_t value)
{
    uint64_t old = r[slot];
    struct m18_stats prior = *s;
    r[slot] = value;
    assert(!m18_accept(s, r, i, 1, s->end + 2 * M18_RATE));
    assert(!memcmp(&prior, s, sizeof(prior)));
    r[slot] = old;
}

int main(void)
{
    struct m18_stats s = {0};
    uint64_t summary[8] = {0x2143533831494d55ULL, 22, 0, 0, 0, 0, 1, 0};
    assert(m18_result(&s, summary, 4, 0, 0, 0) == 22);
    for (unsigned i = 0; i < M18_TOTAL; ++i) {
        uint64_t r[8] = {i + 1, i ? s.end : 1, M18_STEP + 10, 2 * M18_STEP + 4,
                         2 * M18_STEP + 7, 2, 2, ((i & 1 ? 0x21ULL : 0x12ULL) << 32) | 2};
        reject(&s, r, i, 0, i);
        reject(&s, r, i, 1, r[1] - 1);
        reject(&s, r, i, 2, M18_STEP - 1);
        reject(&s, r, i, 2, 2 * M18_STEP);
        reject(&s, r, i, 3, 2 * M18_STEP - 1);
        reject(&s, r, i, 3, r[4] + 1);
        reject(&s, r, i, 4, 2 * M18_RATE);
        reject(&s, r, i, 5, 0);
        reject(&s, r, i, 6, 3);
        reject(&s, r, i, 7, r[7] ^ (0x33ULL << 32));
        reject(&s, r, i, 7, r[7] - 2);
        if (i) reject(&s, r, i, 7, r[7] | 0xffffffffULL);
        assert(!m18_accept(&s, r, i, 1, r[1] + r[4] - 1));
        assert(m18_accept(&s, r, i, 1, r[1] + r[4]));
        assert(!m18_accept(&s, r, i, 1, s.end));
        summary[1] = i + 1 == M18_TOTAL ? 0 : 26;
        summary[2] = 255;
        summary[3] = summary[7] = (i + 1) * 2;
        summary[4] = s.end - 1;
        summary[5] = i + 1;
        assert(m18_result(&s, summary, 6, i + 1, 2 * (i + 1), s.end) == summary[1]);
    }
    assert(s.max_late == 10 && s.irq == 1200 && s.switches == 1200);
#ifndef M18_SHORT
    assert(summary[4] > 0xffffffffULL);
#endif
    for (unsigned j = 0; j < 8; ++j) {
        summary[j] ^= 1;
        assert(m18_result(&s, summary, 6, 600, 1200, s.end) != 0);
        summary[j] ^= 1;
    }
    assert(m18_result(&s, summary, 6, 600, 1199, s.end) == 27);
    assert(m18_result(&s, summary, 6, 600, 1200, M18_BUDGET) == 27);
    assert(m18_expired(1, 1, 5 * M18_RATE + 1));
    assert(!m18_expired(1, 1, 5 * M18_RATE));
    assert(m18_expired(0, M18_BUDGET - 1, M18_BUDGET));
    return 0;
}
