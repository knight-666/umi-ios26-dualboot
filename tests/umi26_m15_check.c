#include <assert.h>
#include <stdint.h>
#include "../loader/umi26_m15_check.h"

int main(void)
{
    uint64_t end = 0;
    for (unsigned n = 1; n <= 5; ++n) {
        uint64_t slot[] = {n, end + 1000, 192000, 27, 5, n, n, n};
        assert(m15_record(slot, n, end));
        assert(!m15_record(slot, n - 1, end));
        assert(!m15_record(slot, n + 1, end));
        assert(!m15_record(slot, n, slot[1] + 1));
        for (unsigned k = 0; k < 8; ++k) {
            uint64_t original = slot[k];
            slot[k] = UINT64_MAX;
            assert(!m15_record(slot, n, end));
            slot[k] = original;
        }
        slot[2] = 191999;
        assert(!m15_record(slot, n, end));
        slot[2] = 19200000;
        assert(!m15_record(slot, n, end));
        end = slot[1] + 192000;
    }
    uint64_t r[] = {0x2149523531494d55ULL, 0, 27, 5, 192000, 5, 1, 5};
    assert(!m15_decode(r, 5, 5, 5, 5, 192000));
    for (unsigned n = 0; n < 5; ++n) {
        assert(m15_decode(r, 5, n, 5, 5, 192000));
        assert(m15_decode(r, 5, 5, n, n, 192000) == 25);
        assert(m15_decode(r, 5, 5, 5, n, 192000) == 25);
    }
    for (unsigned k = 0; k < 8; ++k) {
        uint64_t original = r[k];
        r[k] = k == 1 ? 15 : 0;
        assert(m15_decode(r, 5, 5, 5, 5, 192000));
        r[k] = original;
    }
    assert(m15_decode(r, 5, 5, 5, 5, 192001) == 25);
    r[1] = 23;
    assert(m15_decode(r, 5, 2, 2, 2, 0) == 23);
    r[1] = 25;
    assert(m15_decode(r, 5, 3, 2, 2, 0) == 25);
    r[1] = 24;
    r[6] = 0;
    assert(m15_decode(r, 5, 5, 5, 5, 192000) == 24);
    uint64_t absent[] = {r[0], 22, 0, 0, 0, 0, 1, 0};
    assert(m15_decode(absent, 4, 0, 0, 0, 0) == 22);
    assert(m15_decode(absent, 4, 0, 1, 1, 0) == 15);
    assert(m15_decode(absent, 5, 0, 0, 0, 0) == 15);
}
