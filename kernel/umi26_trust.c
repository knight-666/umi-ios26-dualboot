/* Read-only EARLY_BOOT diagnostic. No registration, policy or verification calls. */
#include <libkern/libkern.h>
#include <libkern/img4/interface.h>
#include <libkern/amfi/amfi.h>
#include "umi26_trust.h"

/* Recheck the field selection if any of the input headers change. */
_Static_assert(IMG4_INTERFACE_VERSION == 20, "review Image4 API");
_Static_assert(KERN_AMFI_INTERFACE_VERSION == 7, "review AMFI API");
_Static_assert(TRUST_CACHE_INTERFACE_VERSION == 4, "review TrustCache API");

void
umi26_trust_sample(char *log)
{
    const img4_interface_t *image = img4if;
    const amfi_t *integrity = amfi;
    enum umi26_service image_state = UMI26_ABSENT, amfi_state = UMI26_ABSENT;

    if (image) {
        /* Do not interpret fields from an unknown revision. The equality
         * check here is for this observer only, not an XNU loading rule. */
        if (image->i4if_version != IMG4_INTERFACE_VERSION)
            image_state = UMI26_REVISION;
        else
            image_state = image->i4if_v7.runtime_default ? UMI26_PRESENT : UMI26_NO_RUNTIME;
    }
    if (integrity) {
        const TrustCacheInterface_t *tc = &integrity->TrustCache;
        if (tc->version < 2 || tc->version > TRUST_CACHE_INTERFACE_VERSION)
            amfi_state = UMI26_REVISION;
        else
            amfi_state = tc->loadModule && tc->load && tc->query && tc->getCapabilities
                ? UMI26_PRESENT : UMI26_NO_RUNTIME;
    }
    umi26_service_lines(log, image_state, amfi_state);
}
