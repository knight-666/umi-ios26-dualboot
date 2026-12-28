/* Memory-backed GICR model for the UMI frame layout. No MMIO. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../kernel/umi26_layout.h"

static uint32_t words[0x100000 / 4];
static unsigned reads, writes, syncs;
static uint64_t ticks;
static bool stuck, frozen, refuse_enable;
static uintptr_t selected;

static uint64_t irq_ticks(void)
{
    if (!frozen) ticks += 9600;
    return ticks;
}
static uint64_t irq_read64(uintptr_t addr)
{
    assert(addr % 0x20000 == 8 && addr + 8 <= sizeof(words));
    ++reads;
    return words[addr/4] | ((uint64_t)words[addr/4 + 1] << 32);
}
static uint32_t irq_read32(uintptr_t addr)
{
    assert(addr >= selected && addr < selected + 0x20000 && addr % 4 == 0);
    ++reads;
    return words[addr/4];
}
static void irq_write32(uintptr_t addr, uint32_t val)
{
    assert(addr >= selected && addr < selected + 0x20000);
    unsigned bit = 1u << 27;
    ++writes;
    switch (addr - selected) {
    case 0x14:
        assert(val == (words[addr/4] & ~2u));
        if (!stuck) words[addr/4] = val & ~4u;
        break;
    case 0x10080:
        assert(val == (words[addr/4] | bit));
        words[addr/4] = val;
        break;
    case 0x10180:
        assert(val == bit);
        words[(selected + 0x10100)/4] &= ~bit;
        break;
    case 0x10280:
        assert(val == bit);
        words[(selected + 0x10200)/4] &= ~bit;
        break;
    case 0x10100:
        assert(val == bit);
        if (!refuse_enable) words[addr/4] |= bit;
        break;
    default:
        assert(0 && "unexpected write");
    }
}
static void irq_write8(uintptr_t addr, uint8_t val)
{
    assert(addr == selected + 0x10400 + 27 && val == 0xa0);
    ++writes;
    ((uint8_t *)words)[addr] = val;
}
static void irq_sync(void) { ++syncs; }
#include "../kernel/umi26_irq.h"

static void reset(void)
{
    memset(words, 0, sizeof(words));
    reads = writes = syncs = 0;
    stuck = frozen = refuse_enable = false;
    ticks = 0;
    selected = 7 * UMI26_FRAME;
    for (unsigned i = 0; i < 8; ++i)
        words[(i * UMI26_FRAME + 12) / 4] = i << 8;
    words[(selected + 8) / 4] = 16;
}

int main(void)
{
    uintptr_t frame = 0;
    reset();
    assert(umi26_find_frame(0, UMI26_AFFINITY, &frame));
    assert(frame == selected && reads == 8 && writes == 0);
    words[(selected + 0x14)/4] = 6;
    words[(selected + 0x10100)/4] = 1u << 30;
    words[(selected + 0x10200)/4] = 0xffffffff;
    words[(selected + 0x10080)/4] = 0x55;
    assert(umi26_enable_timer(frame));
    assert(words[(selected + 0x10080)/4] == (0x55 | UMI26_PPI_BIT));
    assert(words[(selected + 0x10100)/4] == ((1u << 30) | UMI26_PPI_BIT));
    assert(words[(selected + 0x10200)/4] == ~UMI26_PPI_BIT);
    assert(syncs == 4 && writes == 6);

    reset();
    words[2] = 16;
    assert(!umi26_find_frame(0, UMI26_AFFINITY, &frame) && reads == 1);
    reset();
    words[2] = 2;
    words[(UMI26_FRAME + 12)/4] = UMI26_AFFINITY;
    assert(umi26_find_frame(0, UMI26_AFFINITY, &frame) && frame == selected && reads == 7);
    reset();
    words[2] = words[3] = UINT32_MAX;
    assert(!umi26_find_frame(0, UMI26_AFFINITY, &frame));
    reset();
    words[(selected + 8)/4] = 0;
    assert(!umi26_find_frame(0, 0x800, &frame) && reads == 8);
    reset();
    words[(selected + 0x10300)/4] = UMI26_PPI_BIT;
    assert(!umi26_enable_timer(selected) && !writes);
    reset();
    words[(selected + 0x14)/4] = 6;
    stuck = true;
    assert(!umi26_enable_timer(selected) && reads < 300 && writes == 1);
    reset();
    frozen = true;
    words[selected/4] = 8;
    assert(!umi26_enable_timer(selected) && reads < 1000010 && !writes);
    reset();
    refuse_enable = true;
    assert(!umi26_enable_timer(selected));
    puts("PASS: core 7 GICR, PPI 27 isolation, frame bounds, timeouts and readback");
}
