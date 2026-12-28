/* UMI XNU 12377 arm64 requests four 64-byte blocks from the bootloader. */
#ifndef UMI26_SEED_H
#define UMI26_SEED_H
#include "umi_rng.h"
#define UMI26_SEED_BYTES 256

static efi_status
umi26_seed(efi_boot_services *bs, uint8_t seed[UMI26_SEED_BYTES])
{
    for (unsigned at = 0; at < UMI26_SEED_BYTES; at += 64) {
        efi_status result = umi_rng_seed(bs, seed + at);
        if (!EFI_ERROR(result)) {
            for (unsigned prev = 0; prev < at; prev += 64) {
                unsigned diff = 0;
                for (unsigned i = 0; i < 64; ++i)
                    diff |= seed[at + i] ^ seed[prev + i];
                if (!diff) result = EFI_ERROR_BIT | 7;
            }
        }
        if (EFI_ERROR(result)) {
            umi_rng_wipe(seed, UMI26_SEED_BYTES);
            return result;
        }
    }
    return 0;
}
#endif
