/* No fixed addresses are dereferenced on the host. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../loader/umi26_m11_handoff.h"

int main(int argc, char **argv)
{
    const uint64_t token = 0x41234567; /* synthetic 31-bit run marker */
    static uint8_t guarded[0x14000 + 2], reference[0x14000];
    uint8_t *page = guarded + 1;
    assert(argc == 2);
    FILE *input = fopen(argv[1], "rb");
    assert(input && fread(reference, 1, sizeof(reference), input) == sizeof(reference));
    assert(fgetc(input) == EOF && !ferror(input));
    fclose(input);
    memset(guarded, 0xa5, sizeof(guarded));
    assert(!m11_prepare(0, token) && !m11_check(0, token));
    assert(!m11_prepare(page, 0) && !m11_check(page, 0));
    for (unsigned i = 0; i < sizeof(guarded); ++i) assert(guarded[i] == 0xa5);
    assert(m11_prepare(page, token));
    assert(!memcmp(page, reference, sizeof(reference)));
    assert(m11_check(page, token) && !m11_check(page, token + 1));
    /* Tree counts, name, length, padding, CPU, run token, tail and arguments.
     * Even a corrupted length must never control the checker's extent. */
    static const unsigned offsets[] = {
        0, 4, 8, 43, 44, 56, 107, 144, 151, 188, 228, 268, 352, 500, 540, 624,
        872, 951, 952, 0x3fff, 0x4000, 0xffff, 0x10000, 0x10008, 0x10010,
        0x10018, 0x10020, 0x10028, 0x10060, 0x1006b, 0x1006c, 0x1007c,
        0x10470, 0x10478, 0x13fff
    };
    for (unsigned i = 0; i < sizeof(offsets) / sizeof(*offsets); ++i) {
        unsigned off = offsets[i];
        page[off] ^= 0xff;
        assert(!m11_check(page, token));
        assert(page[off] == (uint8_t)(reference[off] ^ 0xff));
        page[off] ^= 0xff;
    }
    assert(m11_check(page, token) && !memcmp(page, reference, sizeof(reference)));
    assert(m11_prepare(page, token + 1));
    assert(m11_check(page, token + 1) && !m11_check(page, token));
    assert(guarded[0] == 0xa5 && guarded[sizeof(guarded) - 1] == 0xa5);
    return 0;
}
