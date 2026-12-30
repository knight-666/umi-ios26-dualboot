/* Model the local, private interrupt frame only. All unexpected reads
 * and writes, including any operation clearing pending state, fail. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "../kernel/umi26_layout.h"

enum {
    FRAME = 0xe0000, TIMER = 1u << 27, OTHER = 1u << 30,
    CTLR = 0, WAKER = 0x14, GROUP = 0x10080, ENABLE = 0x10100,
    DISABLE = 0x10180, PENDING = 0x10200, ACTIVE = 0x10300, PRIORITY = 0x10418
};
static uint32_t reg[0x20000 / 4], saved[0x20000 / 4];
#define R(field) reg[(field)/4]
static uint64_t ticks;
static unsigned writes, reads, refused, affinity;
static bool stopped;

static uint64_t irq_ticks(void) { return stopped ? ticks : (ticks += 19200); }
static uint64_t irq_read64(uintptr_t addr)
{
    assert(addr == FRAME + 8);
    return (uint64_t)affinity << 32;
}
static uint32_t irq_read32(uintptr_t addr)
{
    uintptr_t off = addr - FRAME;
    assert(off == CTLR || off == WAKER || off == ENABLE || off == PENDING ||
           off == ACTIVE || off == PRIORITY || off == GROUP);
    ++reads;
    return R(off);
}
static void irq_write32(uintptr_t addr, uint32_t val)
{
    uintptr_t off = addr - FRAME;
    ++writes;
    switch (off) {
#ifdef UMI26_QEMU_PAIRED
    case WAKER:
        assert((R(WAKER) ^ val) == 2);
        if (refused != WAKER) R(WAKER) = (val & ~4u) | ((val & 2) << 1);
        break;
    case GROUP:
        assert(!(R(ENABLE) & TIMER) && !((R(GROUP) ^ val) & ~TIMER));
        if (refused != GROUP) R(GROUP) = val;
        break;
#endif
    case DISABLE:
        assert(val == TIMER);
        if (refused != DISABLE) R(ENABLE) &= ~TIMER;
        break;
    case ENABLE:
        assert(val == TIMER);
        if (refused != ENABLE) R(ENABLE) |= TIMER;
        break;
    default: assert(0 && "unexpected GICR write");
    }
}
static void irq_write8(uintptr_t addr, uint8_t val)
{
    assert(addr == FRAME + PRIORITY + 3 && !(R(ENABLE) & TIMER));
    ++writes;
    if (refused != PRIORITY)
        R(PRIORITY) = (R(PRIORITY) & 0xffffffu) | ((uint32_t)val << 24);
}
static void irq_sync(void) {}
#include "../kernel/umi26_irq.h"
#include "../kernel/umi26_m14_gic.h"

static struct m14_bank local;
static void reset(void)
{
    memset(reg, 0, sizeof(reg));
    memset(&local, 0, sizeof(local));
    ticks = reads = writes = refused = 0;
    stopped = false;
    affinity = UMI26_AFFINITY;
    R(ENABLE) = OTHER;
    R(PENDING) = 0x55;
    R(GROUP) = 0x5a;
    R(PRIORITY) = 0x30211203;
    R(WAKER) = 0x80000000;
}

static void roundtrip(bool enabled, bool group1, bool asleep)
{
    reset();
    if (enabled) R(ENABLE) |= TIMER;
    if (group1) R(GROUP) |= TIMER;
    if (asleep) R(WAKER) |= 6;
    memcpy(saved, reg, sizeof(reg));
    assert(m14_prepare(&local, FRAME));
    assert(!m14_prepare(&local, FRAME));
    assert(R(ENABLE) == (OTHER | TIMER) && R(PRIORITY) == 0xa0211203);
    assert(R(WAKER) == 0x80000000 && R(PENDING) == 0x55);
#ifdef UMI26_QEMU_PAIRED
    assert(R(GROUP) == (0x5a | TIMER));
#else
    assert(R(GROUP) == saved[GROUP/4]);
#endif
    assert(m14_restore(&local));
    assert(!memcmp(saved, reg, sizeof(reg)));
}
static void reject_without_write(void)
{
    assert(!m14_prepare(&local, FRAME));
    assert(m14_restore(&local) && !writes);
}
static void reject_and_restore(unsigned fault)
{
    reset();
    refused = fault;
    memcpy(saved, reg, sizeof(reg));
    assert(!m14_prepare(&local, FRAME));
    assert(m14_restore(&local) && !memcmp(saved, reg, sizeof(reg)));
}
int main(void)
{
    (void)umi26_enable_timer;
    (void)umi26_find_frame;
    for (int i = 0; i < 4; ++i) {
        roundtrip(i & 1, i & 2, false);
#ifdef UMI26_QEMU_PAIRED
        roundtrip(i & 1, i & 2, true);
#endif
    }
    reset(); affinity += 1; reject_without_write();
    reset(); R(ACTIVE) = TIMER; reject_without_write();
    reset(); R(PENDING) |= TIMER; reject_without_write();
    reset(); R(PENDING) |= OTHER; reject_without_write();
    reset(); R(WAKER) |= 2; reject_without_write();
    reset(); R(WAKER) |= 4; reject_without_write();
    reset(); R(CTLR) = 8; reject_without_write(); assert(reads < 150);
    reset(); R(CTLR) = 8; stopped = true; reject_without_write(); assert(reads < 1000010);
    reject_and_restore(ENABLE);
    reject_and_restore(PRIORITY);
#ifdef UMI26_QEMU_PAIRED
    reject_and_restore(GROUP);
    reset(); R(WAKER) |= 6; refused = WAKER;
    assert(!m14_prepare(&local, FRAME) && m14_restore(&local));
    reset(); R(WAKER) |= 6; assert(m14_prepare(&local, FRAME));
    refused = WAKER; assert(!m14_restore(&local));
#else
    reset(); R(WAKER) |= 6; reject_without_write();
#endif
    reset(); assert(m14_prepare(&local, FRAME));
    refused = DISABLE; assert(!m14_restore(&local));
    reset(); assert(m14_prepare(&local, FRAME));
    refused = PRIORITY; assert(!m14_restore(&local));
    reset(); assert(m14_prepare(&local, FRAME));
    R(PENDING) |= TIMER; assert(!m14_restore(&local));
    assert(R(PENDING) == (TIMER | 0x55) && R(ENABLE) == OTHER);
    reset(); assert(m14_prepare(&local, FRAME));
    R(ACTIVE) = TIMER; assert(!m14_restore(&local));
    assert(R(ACTIVE) == TIMER && R(ENABLE) == OTHER);
}
