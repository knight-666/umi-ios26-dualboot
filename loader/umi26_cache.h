/* Common EL1 mapping checks and cache maintenance for M8 and M9. */
#ifndef UMI26_CACHE_H
#define UMI26_CACHE_H
static int m8_identity(uint64_t va, int writable)
{
    uint64_t par, old = READ_SYSREG(PAR_EL1);
    if (writable)
        __asm__ volatile("at s1e1w, %0" :: "r"(va) : "memory");
    else
        __asm__ volatile("at s1e1r, %0" :: "r"(va) : "memory");
    __asm__ volatile("isb" ::: "memory");
    par = READ_SYSREG(PAR_EL1);
    __asm__ volatile("msr par_el1, %0\nisb" :: "r"(old) : "memory");
    return !(par & 1) && (par & 0x0000fffffffff000ULL) == (va & ~4095ULL);
}

static unsigned m8_line(void) { return 4u << ((READ_SYSREG(CTR_EL0) >> 16) & 15); }
static void m8_sync(uint64_t start, uint64_t bytes, int invalidate)
{
    unsigned line = m8_line();
    __asm__ volatile("dsb sy" ::: "memory");
    for (uint64_t p = start; p < start + bytes; p += line) {
        if (invalidate)
            __asm__ volatile("dc ivac, %0" :: "r"(p) : "memory");
        else
            __asm__ volatile("dc civac, %0" :: "r"(p) : "memory");
    }
    __asm__ volatile("dsb sy" ::: "memory");
}
#endif
