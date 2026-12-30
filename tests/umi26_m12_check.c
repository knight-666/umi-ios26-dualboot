#include <assert.h>
#include <stdint.h>
#define M12_TOP 0x104000000ULL
#define M12_LIMIT 0x17ff00000ULL
#include "../loader/umi26_m12_check.h"
int main(void)
{
    const uint64_t magic = 0x214556494c554e58ULL;
    uint64_t root = 0x104004000ULL, boot = 0x10310c000ULL;
    assert(m12_progress_ok(0, 4) && m12_progress_ok(2, 2));
    assert(!m12_progress_ok(1, 0) && !m12_progress_ok(4, 5));
    assert(!m12_progress_ok(0, 0x100000004ULL));
    assert(m12_finished(4, magic, 64, 7, root, boot, 0, 0));
    assert(!m12_finished(3, magic, 64, 7, root, boot, 0, 0));
    assert(!m12_finished(4, 0, 64, 7, root, boot, 0, 0));
    assert(!m12_finished(4, magic, 48, 7, root, boot, 0, 0));
    assert(!m12_finished(4, magic, 64, 0, root, boot, 0, 0));
    assert(!m12_finished(4, magic, 64, 7, root, boot, 1, 0));
    assert(!m12_finished(4, magic, 64, 7, root, boot, 0, 1));
    uint64_t bad[] = {0, M12_LIMIT, root + 8, boot, boot + 16384, UINT64_MAX};
    for (unsigned i = 0; i < sizeof(bad)/sizeof(*bad); ++i)
        assert(!m12_finished(4, magic, 64, 7, bad[i], boot, 0, 0));
}
