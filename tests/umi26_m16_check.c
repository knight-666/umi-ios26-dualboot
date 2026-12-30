#include <assert.h>
#include <stdint.h>
#define M12_TOP 0x104000000ULL
#define M12_LIMIT 0x17ff00000ULL
#include "../loader/umi26_m16_check.h"

int main(void)
{
    const uint64_t magic = 0x214556494c554e58ULL, boot = M12_TOP + 32768;
    assert(m16_progress_ok(0, 6) && m16_progress_ok(5, 5));
    assert(!m16_progress_ok(6, 5) && !m16_progress_ok(6, 7));
    assert(m16_finished(6, magic, 128, 7, M12_TOP, boot, 5, 3));
    assert(m16_finished(4, magic, 64, 7, M12_TOP, boot, 0, 0));
    assert(!m16_finished(6, magic, 96, 7, M12_TOP, boot, 5, 3));
    assert(!m16_finished(6, magic, 128, 0, M12_TOP, boot, 5, 3));
    assert(!m16_finished(6, magic, 128, 7, boot, boot, 5, 3));
    assert(!m16_finished(6, magic, 128, 7, M12_LIMIT, boot, 5, 3));
    assert(!m16_finished(6, magic, 128, 7, M12_TOP + 1, boot, 5, 3));
    uint64_t r[] = {0x2143533631494d55ULL, 0, 255, 2, 960000, 2, 1, 1};
    unsigned worker = 0;
    assert(!m16_decode(r, 6, 3, &worker) && worker == 1);
    for (unsigned i = 0; i < 8; ++i) {
        uint64_t original = r[i];
        r[i] = i == 1 ? 15 : 0;
        assert(m16_decode(r, 6, 3, &worker) && !worker);
        r[i] = original;
    }
    for (unsigned bit = 1; bit < 256; bit <<= 1) {
        r[2] = 255 ^ bit;
        assert(m16_decode(r, 6, 3, &worker) && !worker);
    }
    r[2] = 255;
    assert(m16_decode(r, 5, 3, &worker) && !worker);
    assert(m16_decode(r, 6, 1, &worker) && !worker);
    r[7] = 2;
    assert(m16_decode(r, 6, 3, &worker) && !worker);
    r[7] = 1;
    r[4] = 959999;
    assert(m16_decode(r, 6, 3, &worker) && !worker);
    r[4] = 19200000;
    assert(m16_decode(r, 6, 3, &worker) && !worker);
    r[1] = 26;
    assert(m16_decode(r, 6, 3, &worker) == 26 && !worker);
    r[1] = 24;
    r[6] = 0;
    assert(m16_decode(r, 6, 3, &worker) == 24 && !worker);
    uint64_t absent[] = {r[0], 22, 0, 0, 0, 0, 1, 0};
    assert(m16_decode(absent, 4, 0, &worker) == 22 && !worker);
    assert(m16_decode(absent, 6, 0, &worker) == 15 && !worker);
}
