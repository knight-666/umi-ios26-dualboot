#include <assert.h>
#include <stdint.h>
#include "../loader/umi26_m17_check.h"

int main(void)
{
    struct m17_stats s = {0};
    uint64_t now = 100;
    for (unsigned i = 0; i < 600; ++i) {
        uint64_t delay = (i % 3 + 1) * 960000ULL * M17_SCALE;
        uint64_t row[8] = {i + 1, now, delay, delay, 1, 1, 3*i + 10, 3*i + 13};
        now += delay;
        for (unsigned j = 0; j < 8; ++j) {
            uint64_t saved = row[j];
            row[j] = j == 6 && !i ? 13 : 0;
            assert(!m17_accept(&s, row, i, 100, now));
            row[j] = saved;
        }
        assert(!m17_accept(&s, row, i + 1, 100, now));
        assert(!m17_accept(&s, row, i, 100, now - 1));
        row[2]--;
        assert(!m17_accept(&s, row, i, 100, now));
        row[2]++;
        assert(m17_accept(&s, row, i, 100, now));
        assert(!m17_accept(&s, row, i, 100, now));
    }
    assert(s.end - s.first == M17_MINIMUM && s.switches == 1800 && !s.max_late);
    uint64_t report[] = {0x2143533731494d55ULL, 0, 255, 600, M17_MINIMUM, 600, 1, 600};
    assert(!m17_result(&s, report, 6, 600, 603, now));
    for (unsigned j = 0; j < 8; ++j) {
        uint64_t saved = report[j];
        report[j] ^= 1;
        assert(m17_result(&s, report, 6, 600, 603, now));
        report[j] = saved;
    }
    assert(m17_result(&s, report, 5, 600, 603, now));
    assert(m17_result(&s, report, 6, 599, 603, now));
    assert(m17_result(&s, report, 6, 600, 599, now));
    assert(m17_result(&s, report, 6, 600, 603, M17_MINIMUM - 1));
    assert(m17_result(&s, report, 6, 600, 603, M17_BUDGET));
    report[1] = 24; report[6] = 0;
    assert(m17_result(&s, report, 6, 600, 603, now) == 24);
    assert(m17_expired(100, 100, 100 + 5 * M17_RATE));
    assert(!m17_expired(100, 100, 99 + 5 * M17_RATE));
    assert(m17_expired(0, M17_BUDGET - 1, M17_BUDGET));
    assert(!m17_expired(0, M17_BUDGET - 1, M17_BUDGET - 1));
}
