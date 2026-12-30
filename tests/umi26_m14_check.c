#include <assert.h>
#include <stdint.h>
#define M12_TOP 0x104000000ULL
#define M12_LIMIT 0x17ff00000ULL
#include "../loader/umi26_m14_check.h"

int main(void)
{
    const uint64_t magic = 0x214556494c554e58ULL, old = M12_TOP + 32768;
    assert(m14_progress_ok(0, 5) && m14_progress_ok(4, 4));
    assert(!m14_progress_ok(5, 4) && !m14_progress_ok(4, 6));
    assert(m14_finished(5, magic, 80, 7, M12_TOP, old, 5, 1));
    assert(m14_finished(4, magic, 64, 7, M12_TOP, old, 0, 0));
    assert(!m14_finished(4, magic, 64, 7, M12_TOP, old, 0, 1));
    assert(!m14_finished(5, magic, 64, 7, M12_TOP, old, 5, 1));
    assert(!m14_finished(5, magic, 80, 7, M12_TOP, old, 0, 1));
    assert(!m14_finished(5, magic, 80, 0, M12_TOP, old, 5, 1));
    assert(!m14_finished(5, magic, 80, 7, old, old, 5, 1));
    assert(!m14_finished(5, magic, 80, 7, M12_LIMIT, old, 5, 1));
    assert(!m14_finished(5, magic, 80, 7, M12_TOP + 1, old, 5, 1));
    uint64_t r[] = {0x2149523431494d55ULL, 0, 27, 5, 192000, 1, 1, 1};
    assert(!m14_decode(r, 5, 1));
    assert(m14_decode(r, 4, 1) && m14_decode(r, 5, 0) && m14_decode(r, 5, 2));
    for (unsigned i = 0; i < 8; ++i) {
        uint64_t old_value = r[i];
        r[i] = i == 1 ? 15 : 0;
        assert(m14_decode(r, 5, 1) == 15);
        r[i] = old_value;
    }
    r[4] = 191999;
    assert(m14_decode(r, 5, 1) == 15);
    r[4] = 19200000;
    assert(m14_decode(r, 5, 1) == 15);
    r[4] = 192000;
    r[3] = 7;
    assert(m14_decode(r, 5, 1) == 15);
    r[1] = 24;
    r[6] = 0;
    assert(m14_decode(r, 5, 1) == 24);
    uint64_t none[] = {r[0], 22, 0, 0, 0, 0, 1, 0};
    assert(m14_decode(none, 4, 0) == 22 && m14_decode(none, 5, 0) == 15);
    none[1] = 23;
    assert(m14_decode(none, 5, 0) == 23 && m14_decode(none, 4, 0) == 15);
}
