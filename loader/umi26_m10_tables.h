/* Private EL1 stage 1 for CPU 7. TTBR0 covers 36 VA bits using L2 and L3.
 * Only the two code views and one mailbox page are valid. */
#ifndef UMI26_M10_TABLES_H
#define UMI26_M10_TABLES_H
#define M10_ALIAS (M9_CODE + M9_SIZE)
#define M10_ROOT (M9_DATA + M9_SIZE)
#define M10_TCR 0x1409cb01cULL
#define M10_ENTRIES 2048u
#define M10_WORDS (3 * M10_ENTRIES)
#define M10_L2(a) (((a) >> 25) & 2047)
#define M10_L3(a) (((a) >> 14) & 2047)
#define M10_ROX (M9_CODE | (1ULL << 54) | 0x783ULL)
#define M10_RWNX (M9_DATA | (3ULL << 53) | 0x703ULL)
_Static_assert(M10_ROOT == 0x140004000ULL && M10_ALIAS == 0x103004000ULL &&
               M10_L2(M9_CODE) == M10_L2(M10_ALIAS) &&
               M10_L2(M9_CODE) != M10_L2(M9_DATA) &&
               M10_WORDS * sizeof(uint64_t) == 3 * M9_SIZE &&
               M10_ROOT + 3 * M9_SIZE < UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE - UMI26_LOG_BYTES,
               "fixed M10 layout");
#ifndef UMI26_M9_MODEL
static volatile uint64_t *m10_tables(void) { return (volatile uint64_t *)M10_ROOT; }
#endif
static uint64_t m10_descriptor(unsigned index)
{
    switch (index) {
    case M10_L2(M9_CODE): return (M10_ROOT + M9_SIZE) | 3;
    case M10_L2(M9_DATA): return (M10_ROOT + 2 * M9_SIZE) | 3;
    case M10_ENTRIES + M10_L3(M9_CODE):
    case M10_ENTRIES + M10_L3(M10_ALIAS): return M10_ROX;
    case 2 * M10_ENTRIES + M10_L3(M9_DATA): return M10_RWNX;
    default: return 0;
    }
}
static int m10_write_tables(int install)
{
    volatile uint64_t *p = m10_tables();
    for (unsigned i = 0; i < M10_WORDS; ++i)
        p[i] = install ? m10_descriptor(i) : 0;
    m8_sync((uintptr_t)p, 3 * M9_SIZE, 0);
    for (unsigned i = 0; i < M10_WORDS; ++i)
        if (p[i] != (install ? m10_descriptor(i) : 0)) return 0;
    return 1;
}
static int m10_translated(volatile struct m9_box *box)
{
    return box->pc == M10_ALIAS && (box->spare[0] & 1) &&
           box->spare[1] == M10_TCR && box->spare[2] == M10_ROOT &&
           (box->spare[3] & 0x000ffffffffff001ULL) == M9_CODE;
}
static int m10_returned(volatile struct m9_box *box)
{
    return !(box->spare[4] & 1) && box->spare[4] == box->spare[6] &&
           box->spare[5] == M9_CODE;
}
#endif
