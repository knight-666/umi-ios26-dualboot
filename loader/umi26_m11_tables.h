/* M11: two 39-bit regions, using 16 KiB pages instead of mapping whole
 * 32 MiB blocks. Both code views can share a read-only leaf table. */
#ifndef UMI26_M11_TABLES_H
#define UMI26_M11_TABLES_H
#include "umi26_m11_handoff.h"
#define M11_ROOT0 (M9_DATA + M9_SIZE)
#define M11_ROOT1 (M11_ROOT0 + M9_SIZE)
#define M11_REGIME 0x17519b519ULL
#define M11_HIGH_CODE (UMI26_VIRT_BASE + M9_CODE - UMI26_TRIAL_BASE)
#define M11_HIGH_BOX (UMI26_VIRT_BASE + M9_DATA - UMI26_TRIAL_BASE)
#define M11_INPUT (M9_DATA + 0x40000)
#define M11_INPUT_LEN (UMI26_DT_BYTES + M9_SIZE)
#define M11_TREE_VA (M11_HIGH_BOX + 0x40000)
#define M11_ARG_VA (M11_TREE_VA + UMI26_DT_BYTES)
#define M11_GUARD (M11_TREE_VA + M9_SIZE)
#define M11_L1(a) (((a) >> 36) & 7)
#define M11_L2(a) (((a) >> 25) & 2047)
#define M11_L3(a) (((a) >> 14) & 2047)
#define M11_SLOT(n,i) ((n) * 2048 + (i))
#define M11_NEXT(n) ((M11_ROOT0 + (n) * M9_SIZE) | 3)
#define M11_NX (3ULL << 53)
#define M11_WORDS (6 * 2048)
_Static_assert(M11_HIGH_CODE == 0xfffffff007000000ULL &&
               M11_HIGH_BOX == 0xfffffff044000000ULL &&
               M11_L3(M11_HIGH_CODE) == M11_L3(M9_CODE) &&
               M11_L1(M11_HIGH_CODE) == M11_L1(M11_HIGH_BOX) &&
               M11_L2(M11_HIGH_BOX) == M11_L2(M11_ARG_VA) &&
               M11_ROOT1 == 0x140008000ULL &&
               M11_ROOT0 + 6 * M9_SIZE <= M11_INPUT &&
               M11_INPUT + M11_INPUT_LEN == M9_DATA + M9_DATA_BYTES &&
               M9_DATA + M9_DATA_BYTES < UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE - UMI26_LOG_BYTES,
               "M11 fixed layout");
#ifndef UMI26_M9_MODEL
static volatile uint64_t *m11_tables(void) { return (volatile uint64_t *)M11_ROOT0; }
static volatile uint8_t *m11_input(void) { return (volatile uint8_t *)M11_INPUT; }
#endif
static uint64_t m11_descriptor(unsigned i)
{
    switch (i) {
    case M11_SLOT(0, M11_L1(M9_CODE)): return M11_NEXT(2);
    case M11_SLOT(1, M11_L1(M11_HIGH_CODE)): return M11_NEXT(3);
    case M11_SLOT(2, M11_L2(M9_CODE)):
    case M11_SLOT(3, M11_L2(M11_HIGH_CODE)): return M11_NEXT(4);
    case M11_SLOT(3, M11_L2(M11_HIGH_BOX)): return M11_NEXT(5);
    case M11_SLOT(4, M11_L3(M9_CODE)): return M9_CODE | (1ULL << 54) | 0x783;
    case M11_SLOT(5, M11_L3(M11_HIGH_BOX)): return M9_DATA | M11_NX | 0x703;
    case M11_SLOT(5, M11_L3(M11_TREE_VA)): return M11_INPUT | M11_NX | 0x783;
    case M11_SLOT(5, M11_L3(M11_ARG_VA)): return (M11_INPUT + UMI26_DT_BYTES) | M11_NX | 0x783;
    default: return 0;
    }
}
static int m11_install(int enable)
{
    volatile uint64_t *p = m11_tables();
    for (unsigned i = 0; i < M11_WORDS; ++i)
        p[i] = enable ? m11_descriptor(i) : 0;
    m8_sync((uintptr_t)p, 6 * M9_SIZE, 0);
    for (unsigned i = 0; i < M11_WORDS; ++i)
        if (p[i] != (enable ? m11_descriptor(i) : 0)) return 0;
    return 1;
}
static int m11_inputs(uint64_t token)
{
    volatile uint8_t *p = m11_input();
    if (!m11_prepare(p, token)) return 0;
    m8_sync((uintptr_t)p, M11_INPUT_LEN, 0);
    return m11_check(p, token);
}
static int m11_clear(void)
{
    volatile uint8_t *p = m11_input();
    for (unsigned i = 0; i < M11_INPUT_LEN; ++i) p[i] = 0;
    m8_sync((uintptr_t)p, M11_INPUT_LEN, 0);
    return m11_install(0);
}
/* For each live sample check both roots, the cache bits, high PC, PAR and
 * addresses actually used for the two pieces of the boot handoff. */
static int m11_translated(volatile struct m9_box *box)
{
    return box->pc == M11_HIGH_CODE && (box->spare[0] & 0x1005) == 0x1005 &&
           box->spare[1] == M11_REGIME && box->spare[2] == M11_ROOT1 &&
           (box->spare[3] & 0x000ffffffffff001ULL) == M9_CODE &&
           box->spare[4] == M11_ARG_VA && box->spare[5] == M11_TREE_VA &&
           box->spare[6] == M11_ROOT0 && box->spare[8] == 0xff;
}
/* Exit record replaces PC, affinity and EL only after the last ACK.
 * Same-EL synchronous data abort, valid FAR, load, L3 translation fault. */
static int m11_returned(volatile struct m9_box *box)
{
    return !(box->spare[4] & 1) && box->spare[4] == box->spare[6] &&
           box->spare[5] == M9_CODE && box->pc == M11_HIGH_CODE + 2048 &&
           box->affinity == M11_GUARD && (box->el & 0xfe0007ff) == 0x96000007;
}
#endif
