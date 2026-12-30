#include <assert.h>
#include <stdint.h>
#include "../loader/umi26_m13_check.h"

int main(void)
{
    uint64_t r[] = {0x2144523331494d55ULL, 0x12, 0x70000000010ULL, 0xe0000, 0, 1, 7, 12};
    unsigned f;
    assert(m13_decode(r, 0x700, &f) && f == 255);
    assert(!m13_decode(r, 7, &f) && !(f & 1));
    r[0] = 0;
    assert(!m13_decode(r, 0x700, &f) && !f);
    r[0] = 0x2144523331494d55ULL;
    r[3] = 0x100000;
    assert(!m13_decode(r, 0x700, &f));
    r[3] = 1;
    assert(!m13_decode(r, 0x700, &f));
    r[3] = 0xe0000;
    r[1] = 0x80000012;
    r[4] = 6;
    r[5] = 0;
    r[6] = 4;
    assert(m13_decode(r, 0x700, &f) && f == 0x11);
    r[7] = 0;
    assert(!m13_decode(r, 0x700, &f) && f == 1);
    r[7] = UINT64_MAX;
    assert(!m13_decode(r, 0x700, &f));
    r[7] = 1;
    r[1] = UINT32_MAX;
    assert(!m13_decode(r, 0x700, &f));
    r[1] = 0x50;
    r[2] = 0x701000711ULL;
    r[5] = 7;
    r[6] = 0;
    assert(m13_decode(r, 7, &f) && f == 0x19);
    r[5] = UINT64_MAX;
    assert(!m13_decode(r, 7, &f) && f == 0x11);
    r[5] = 7;
    r[2] = r[3] = r[4] = UINT64_MAX;
    assert(!m13_decode(r, 7, &f) && f == 0x18);
}
