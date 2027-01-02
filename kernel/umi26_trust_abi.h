#ifndef UMI26_TRUST_ABI_H
#define UMI26_TRUST_ABI_H

/* UMI ARM64, XNU 12377.121.6. Compile with the trust cache consumer's
 * settings. These checks neither supply callbacks nor call the external API. */
#define UMI_SIZE(t, n) _Static_assert(sizeof(t) == (n), "review size of " #t)
#define UMI_FIELD(t, f, n) \
    _Static_assert(__builtin_offsetof(t, f) == (n), "review offset of " #t "." #f)
#define UMI_METHOD(f, api) \
    _Static_assert(__builtin_types_compatible_p(__typeof__(((TrustCacheInterface_t *)0)->f), \
                                              __typeof__(&api)), "review signature of " #f)

_Static_assert(IMG4_INTERFACE_VERSION == 20, "review Image4 API");
_Static_assert(KERN_AMFI_INTERFACE_VERSION == 7, "review AMFI API");
_Static_assert(TRUST_CACHE_INTERFACE_VERSION == 4, "review TrustCache API");
UMI_SIZE(img4_interface_t, 968);
UMI_FIELD(img4_interface_t, i4if_v7.runtime_default, 400);
UMI_SIZE(amfi_t, 528);
UMI_FIELD(amfi_t, TrustCache, 280);
UMI_SIZE(TrustCacheInterface_t, 128);
UMI_FIELD(TrustCacheInterface_t, loadModule, 8);
UMI_FIELD(TrustCacheInterface_t, load, 16);
UMI_FIELD(TrustCacheInterface_t, query, 24);
UMI_FIELD(TrustCacheInterface_t, getCapabilities, 32);
UMI_FIELD(TrustCacheInterface_t, queryGetTCType, 40);
UMI_FIELD(TrustCacheInterface_t, queryGetCapabilities, 48);
UMI_FIELD(TrustCacheInterface_t, queryGetHashType, 56);
UMI_FIELD(TrustCacheInterface_t, queryGetFlags, 64);
UMI_FIELD(TrustCacheInterface_t, queryGetConstraintCategory, 72);
UMI_FIELD(TrustCacheInterface_t, queryGetUUID, 80);
UMI_FIELD(TrustCacheInterface_t, constructInvalid, 88);
UMI_FIELD(TrustCacheInterface_t, checkRuntimeForUUID, 96);
UMI_FIELD(TrustCacheInterface_t, extractModule, 104);
UMI_FIELD(TrustCacheInterface_t, getModule, 112);
UMI_FIELD(TrustCacheInterface_t, getUUID, 120);

/* This method is absent from the older external API. Check the expected
 * v4 consumer type separately, without declaring a provider symbol. */
_Static_assert(kUUIDSize == 16, "review UUID length");
_Static_assert(__builtin_types_compatible_p(__typeof__(((TrustCacheInterface_t *)0)->queryGetUUID),
    TCReturn_t (*)(const TrustCacheQueryToken_t *, uint8_t *)), "review queryGetUUID");

UMI_SIZE(TrustCache_t, 40);
UMI_SIZE(TrustCacheRuntime_t, 40);
UMI_SIZE(TrustCacheMutableRuntime_t, 8);
UMI_SIZE(TrustCacheQueryToken_t, 16);
UMI_SIZE(TCReturn_t, 4);

/* Compare declarations with the separately staged TrustCache/API.h.
 * The older API has no independent declaration for queryGetUUID. */
UMI_METHOD(loadModule, trustCacheLoadModule);
UMI_METHOD(load, trustCacheLoad);
UMI_METHOD(query, trustCacheQuery);
UMI_METHOD(getCapabilities, trustCacheGetCapabilities);
UMI_METHOD(queryGetTCType, trustCacheQueryGetTCType);
UMI_METHOD(queryGetCapabilities, trustCacheQueryGetCapabilities);
UMI_METHOD(queryGetHashType, trustCacheQueryGetHashType);
UMI_METHOD(queryGetFlags, trustCacheQueryGetFlags);
UMI_METHOD(queryGetConstraintCategory, trustCacheQueryGetConstraintCategory);
UMI_METHOD(constructInvalid, trustCacheConstructInvalid);
UMI_METHOD(checkRuntimeForUUID, trustCacheCheckRuntimeForUUID);
UMI_METHOD(extractModule, trustCacheExtractModule);
UMI_METHOD(getModule, trustCacheGetModule);
UMI_METHOD(getUUID, trustCacheGetUUID);

#undef UMI_METHOD
#undef UMI_FIELD
#undef UMI_SIZE
#endif
