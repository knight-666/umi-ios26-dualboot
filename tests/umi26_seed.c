/* Exercise the pinned EFI helper with a mock service. Test bytes never leave this program. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "umi26_seed.h"

static unsigned calls, fail_call, repeat_call;
static efi_status read_mock(umi_efi_rng *self, const efi_guid *algorithm, uint64_t n, uint8_t *out)
{
    assert(self && algorithm && n == 64);
    ++calls;
    unsigned sample = calls == repeat_call ? 1 : calls;
    for (unsigned i = 0; i < n; ++i)
        out[i] = (uint8_t)(i + sample);
    return calls == fail_call ? EFI_ERROR_BIT | 7 : 0;
}

static efi_status locate(const efi_guid *guid, void *registration, void **iface)
{
    static umi_efi_rng rng = {.get_rng = read_mock};
    assert(guid && !registration);
    *iface = &rng;
    return 0;
}

int main(void)
{
    efi_boot_services bs = {.locate_protocol = locate};
    uint8_t buf[256], zero[256] = {0};
    assert(sizeof(buf) == UMI26_SEED_BYTES);
    assert(!umi26_seed(&bs, buf) && calls == 8);
    for (unsigned i = 0; i < sizeof(buf); ++i)
        assert(buf[i] == i % 64 + 1 + 2 * (i / 64));
    for (unsigned fault = 1; fault <= 12; ++fault) {
        calls = 0;
        fail_call = fault <= 8 ? fault : 0;
        repeat_call = fault <= 8 ? 0 : fault == 9 ? 2 : 3 + 2 * (fault - 10);
        memset(buf, 0xab, sizeof(buf));
        assert(EFI_ERROR(umi26_seed(&bs, buf)));
        assert(!memcmp(buf, zero, sizeof(buf)));
    }
    assert(EFI_ERROR(umi26_seed(NULL, buf)));
    puts("PASS: EFI seed size, eight read failures, repeated blocks, missing service and cleanup");
}
