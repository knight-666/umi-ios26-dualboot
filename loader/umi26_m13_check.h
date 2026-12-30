/* Only CPU 0 interprets this record. It never addresses MMIO. */
#ifndef UMI26_M13_CHECK_H
#define UMI26_M13_CHECK_H
static int m13_decode(const uint64_t *r, uint64_t affinity, unsigned *flags)
{
    *flags = 0;
    if (r[0] != 0x2144523331494d55ULL) return 0;
    unsigned f = 0;
    if (r[1] <= 0xffffffffULL && r[1] != 0xffffffffULL &&
        (r[1] & 0x80000012) == 0x12) f |= 2;
    if (r[2] >> 32 == affinity && r[3] <= 0xe0000 && !(r[3] & 0x1ffff)) {
        f |= 1;
        if (r[4] <= 0xffffffffULL && !(r[4] & 6)) f |= 4;
    }
    if (r[5] <= 15 && (r[5] & 1)) f |= 8;
    if (r[7] && r[7] < 19200000) f |= 16;
    if (r[6] & 1) {
        f |= 32;
        /* ISTATUS is architecturally unknown when disabled. */
        if (r[6] & 4) f |= 128;
    }
    if (r[6] & 2) f |= 64;
    *flags = f;
    return (f & 17) == 17 && r[1] < 0xffffffffULL && r[4] < 0xffffffffULL &&
           !(r[5] & ~15ULL) && !(r[6] & ~7ULL);
}
#endif
