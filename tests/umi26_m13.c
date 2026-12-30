/* CPU-only model. No write helpers are provided to the M13 sampler. */
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "../kernel/umi26_layout.h"

static uint64_t frames[8], sample[8], count, increment;
static unsigned reads, wakes, dist_reads, publishes, ticks;
static unsigned frame_index;
static uint64_t m13_sre(void) { return 7; }
static uint64_t m13_timer(void) { return 0; }
static uint64_t m13_count(void) { ++ticks; return count += increment; }
static uint64_t irq_read64(uintptr_t p)
{
    assert(p >= UMI26_GIC_RD + 8);
    uintptr_t offset = p - UMI26_GIC_RD - 8;
    assert(!(offset % 0x20000) && offset < 0x100000);
    ++reads;
    return frames[offset / 0x20000];
}
static uint32_t irq_read32(uintptr_t p)
{
    if (p == UMI26_GIC_DIST) { ++dist_reads; return 0x50; }
    assert(p == UMI26_GIC_RD + frame_index * 0x20000 + 0x14);
    ++wakes;
    return 6;
}
static void m13_publish(const volatile void *p)
{
    assert(publishes <= 4 && p == sample + (publishes % 4) * 2);
    assert(sample[0] == (publishes == 4 ? 0x2144523331494d55ULL : 0));
    ++publishes;
}
#include "../kernel/umi26_m13.h"

static void check(unsigned scans, int found, int mapped)
{
    reads = wakes = dist_reads = publishes = ticks = 0;
    memset(sample, 0, sizeof(sample));
    m13_snapshot(sample, mapped ? UMI26_GIC_DIST : 0,
                 mapped ? UMI26_GIC_RD : 0, UMI26_AFFINITY);
    assert(reads == scans && wakes == (unsigned)found && dist_reads == (unsigned)mapped);
    assert(publishes == 5 && sample[0] == UMI26_M13_MAGIC);
    assert(sample[1] == (mapped ? 0x50 : UINT64_MAX));
    assert(sample[2] == (found ? frames[frame_index] : UINT64_MAX));
    assert(sample[3] == (found ? frame_index * 0x20000u : UINT64_MAX));
    assert(sample[4] == (found ? 6 : UINT64_MAX));
    assert(sample[5] == 7 && sample[6] == 0);
}

int main(void)
{
    uint64_t target = ((uint64_t)UMI26_AFFINITY << 32) | 16;
    increment = 17;
    frame_index = 7;
    frames[7] = target;
    check(8, 1, 1);
    assert(sample[7] == 17 && ticks == 2);
    frames[0] = 2; /* VLPIS skips frame 1, even when it would match. */
    frames[1] = frames[2] = target;
    frame_index = 2;
    check(2, 1, 1);
    frames[0] = 16; /* Last */
    check(1, 0, 1);
    frames[0] = UINT64_MAX;
    check(1, 0, 1);
    memset(frames, 0, sizeof(frames));
    check(8, 0, 1);
    check(0, 0, 0);
    frame_index = 0;
    frames[0] = target;
    increment = 0;
    check(1, 1, 1);
    assert(!sample[7] && ticks == M13_TICK_LIMIT + 1);
    count = 10;
    increment = UINT64_MAX;
    check(1, 1, 1);
    assert(!sample[7] && ticks == 2);
    return 0;
}
