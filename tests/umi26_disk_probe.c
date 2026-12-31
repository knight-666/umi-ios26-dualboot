/* Host harness for the disk workers. No processor or platform I/O. */
#include <assert.h>
#include <stdint.h>

static unsigned flushes;
static const volatile void *published[5];
static uint64_t magic[5];

static void m16_flush(const volatile void *p)
{
    assert(flushes < 5);
    published[flushes] = p;
    magic[flushes++] = *(const volatile uint64_t *)p;
}

#include "../kernel/umi26_disk_probe.h"

static void run(unsigned fault, unsigned damage)
{
    flushes = 0;
    umi26_disk_init(fault);
    for (unsigned j = 0; j < 8; ++j) assert(umi26_disk_result[j] == 0);
    unsigned trial = 0;
    for (unsigned b = 0; b < 16; ++b) {
        for (unsigned count = 1; count <= 16 - b; ++count) {
            umi26_disk_read(trial);
            assert(disk_run.first == b && disk_run.count == count);
            if (trial == 15 && damage == 1) disk_output[0] ^= 1;
            if (trial == 15 && damage == 2) disk_output[sizeof(disk_output) - 1] ^= 1;
            if (trial == 16 && damage == 3) disk_output[DISK_PAD + 4096] ^= 1;
            if (trial == 17 && damage == 4) disk_source[0] ^= 1;
            if (trial == 18 && damage == 5) disk_run.first = 16;
            umi26_disk_check(trial);
            if (trial == 17 && damage == 4) disk_source[0] ^= 1;
            ++trial;
        }
    }
    for (; trial < 153; ++trial) {
        umi26_disk_read(trial);
        if (trial == 140 && damage == 6) disk_output[DISK_PAD] ^= 1;
        umi26_disk_check(trial);
    }
    assert(flushes == 0 && !umi26_disk_result[0]);
    umi26_disk_finish();
    assert(flushes == 5);
    for (unsigned j = 0; j < 4; ++j)
        assert(published[j] == &umi26_disk_result[2 * j]);
    assert(!magic[0] && published[4] == &umi26_disk_result[0]);
    assert(magic[4] == 0x214b534944494d55ULL);
    assert(umi26_disk_result[5] == 153 && umi26_disk_result[6] == 153);
}

static void expect(unsigned status, unsigned valid, unsigned rejected,
                   unsigned bytes, unsigned failed)
{
    assert(umi26_disk_result[1] == status);
    assert(umi26_disk_result[2] == valid);
    assert(umi26_disk_result[3] == rejected);
    assert(umi26_disk_result[4] == bytes);
    assert(umi26_disk_result[7] == failed);
}

int main(void)
{
    run(0, 0);
    expect(0, 136, 17, 3342336, 0);
    run(1, 0);
    expect(1, 135, 17, 3338240, 1);
    run(2, 0);
    expect(2, 136, 16, 3342336, 139);
    run(3, 0);
    expect(3, 136, 17, 3342336, 1);
    run(0, 1);
    expect(1, 135, 17, 3342336 - 65536, 16);
    run(0, 2);
    expect(1, 135, 17, 3342336 - 65536, 16);
    run(0, 3);
    expect(1, 135, 17, 3342336 - 4096, 17);
    run(0, 4);
    expect(1, 135, 17, 3342336 - 8192, 18);
    run(0, 5);
    expect(3, 135, 17, 3342336 - 12288, 19);
    run(0, 6);
    expect(1, 136, 16, 3342336, 141);

    flushes = 0;
    umi26_disk_init(0);
    umi26_disk_read(0);
    umi26_disk_finish();
    expect(3, 0, 0, 0, 1);
    flushes = 0;
    umi26_disk_init(0);
    umi26_disk_check(0);
    umi26_disk_finish();
    expect(3, 0, 0, 0, 1);
    flushes = 0;
    umi26_disk_init(0);
    umi26_disk_read(0);
    umi26_disk_read(0);
    umi26_disk_finish();
    expect(3, 0, 0, 0, 1);
    return 0;
}
