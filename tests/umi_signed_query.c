/* Single-threaded, disposable QEMU test. No AMFI table, Image4 hook,
 * process launch, or system trust record. Only the fixed lab program. */
#if !defined(UMI26_QEMU_VIRT) || !defined(ARM64_BOARD_CONFIG_UMI)
#error "UMI virt test only"
#endif
#include <libkern/libkern.h>
#include <kern/startup.h>
#include <kern/kalloc.h>
#include <sys/trust_caches.h>
#include <pexpert/device_tree.h>
#include <machine/machine_routines.h>
#include <libkern/crypto/sha2.h>
#include <libkern/img4/interface.h>
#include <libkern/amfi/amfi.h>
#include "umi26_trust_abi.h"
#include "monocypher-ed25519.h"
#include "lab_samples.h"

#define CHECK(x) do { if (!(x)) { umi26_signed_result[0] = __LINE__; return; } } while (0)
#define LOCAL __attribute__((noinline)) static
#define METHOD(name, fn) _Static_assert(__builtin_types_compatible_p( \
    __typeof__(((TrustCacheInterface_t *)0)->name), __typeof__(&fn)), "check " #name)
#define RC(code) buildTCRet(kTCComponentQuery, code, 0)

/* This private format binds a full file and full directory digest in
 * addition to the short lookup key. It is not an Image4 payload. */
struct record {
    uint8_t domain[16];
    uint8_t file_hash[32];
    uint8_t directory_hash[32];
    uint32_t version;
    uint8_t uuid[kUUIDSize];
    uint32_t count;
    TrustCacheEntry2_t entry;
};
_Static_assert(sizeof(TrustCacheModule2_t) == 24 && sizeof(TrustCacheEntry2_t) == 24,
    "review raw cache format");
_Static_assert(sizeof(struct record) == 128 && __builtin_offsetof(struct record, entry) == 104,
    "review lab format");
_Static_assert(sizeof(sample_program) == 50096 && sizeof(sample_message) == sizeof(struct record),
    "unexpected fixture");

/* The marker object is never attached to a runtime. Its type is invalid for
 * policy use. Only local queries during this self-test can access the record. */
static const TrustCache_t marker = { .type = kTCTypeInvalid };
static TrustCacheRuntime_t scope;
static struct record snapshot;
static bool active;
volatile uint32_t umi26_signed_result[8];
#include "umi_im4p.h"

enum outcome { GOOD, SIGNATURE, SCHEMA, DIRECTORY, PAGE_HASH, FILE_HASH, BUSY };

static void digest(const uint8_t *bytes, size_t size, uint8_t out[32])
{
    SHA256_CTX ctx;
    SHA256_Init(&ctx);
    SHA256_Update(&ctx, bytes, size);
    SHA256_Final(out, &ctx);
}

LOCAL enum outcome
umi26_verify_sample(const struct record *message, const uint8_t signature[64], const uint8_t *file)
{
    if (active) return BUSY;
    struct record candidate = *message;
    ++umi26_signed_result[1];
    if (crypto_ed25519_check(signature, sample_public_key, (const uint8_t *)&candidate,
        sizeof(candidate)) != 0) return SIGNATURE;
    if (memcmp(candidate.domain, "UMI26-TC4-TEST01", 16) ||
        candidate.version != kTCVersion2 || candidate.count != 1 ||
        candidate.entry.hashType != 2 || candidate.entry.flags ||
        candidate.entry.constraintCategory || candidate.entry.reserved0 ||
        memcmp(candidate.uuid, sample_uuid, sizeof(candidate.uuid))) return SCHEMA;
    uint8_t sum[32];
    const uint8_t *directory = file + 49576;
    digest(directory, 520, sum);
    if (memcmp(sum, candidate.directory_hash, 32) ||
        memcmp(sum, candidate.entry.CDHash, kTCEntryHashSize)) return DIRECTORY;
    for (unsigned i = 0; i < 13; ++i) {
        unsigned offset = i * 4096;
        digest(file + offset, i == 12 ? 49552-offset : 4096, sum);
        if (memcmp(sum, directory + 104 + 32*i, 32)) return PAGE_HASH;
    }
    digest(file, sizeof(sample_program), sum);
    if (memcmp(sum, candidate.file_hash, 32)) return FILE_HASH;
    snapshot = candidate;
    active = true;
    ++umi26_signed_result[2];
    return GOOD;
}

static bool raw_ready;

LOCAL TCReturn_t
umi26_lab_query(const TrustCacheRuntime_t *runtime, TCQueryType_t type,
    const uint8_t hash[kTCEntryHashSize], TrustCacheQueryToken_t *token)
{
    if (!token) return RC(kTCReturnInvalidArguments);
    *token = (TrustCacheQueryToken_t){0};
    if (runtime != &scope || type != kTCQueryTypeAll || !hash)
        return RC(kTCReturnInvalidArguments);
    if (!active || !raw_ready || memcmp(hash, snapshot.entry.CDHash, kTCEntryHashSize))
        return RC(kTCReturnNotFound);
    token->trustCache = &marker;
    token->trustCacheEntry = &snapshot.entry;
    ++umi26_signed_result[3];
    return RC(kTCReturnSuccess);
}
METHOD(query, umi26_lab_query);

static bool valid(const TrustCacheQueryToken_t *token)
{
    return active && raw_ready && token && token->trustCache == &marker &&
        token->trustCacheEntry == &snapshot.entry;
}

LOCAL TCReturn_t
umi26_lab_query_uuid(const TrustCacheQueryToken_t *token, uint8_t uuid[kUUIDSize])
{
    if (!uuid || !valid(token)) return RC(kTCReturnInvalidArguments);
    memcpy(uuid, snapshot.uuid, kUUIDSize);
    ++umi26_signed_result[4];
    return RC(kTCReturnSuccess);
}
METHOD(queryGetUUID, umi26_lab_query_uuid);

LOCAL TCReturn_t
umi26_lab_check_uuid(const TrustCacheRuntime_t *runtime, const uint8_t uuid[kUUIDSize],
    const TrustCache_t **result)
{
    if (!result) return RC(kTCReturnInvalidArguments);
    *result = NULL;
    if (runtime != &scope || !uuid) return RC(kTCReturnInvalidArguments);
    if (!active || !raw_ready || memcmp(uuid, snapshot.uuid, kUUIDSize)) return RC(kTCReturnNotFound);
    *result = &marker;
    return RC(kTCReturnSuccess);
}
METHOD(checkRuntimeForUUID, umi26_lab_check_uuid);

LOCAL TCReturn_t
umi26_lab_get_uuid(const TrustCache_t *cache, uint8_t uuid[kUUIDSize])
{
    if (!active || !raw_ready || cache != &marker || !uuid) return RC(kTCReturnInvalidArguments);
    memcpy(uuid, snapshot.uuid, kUUIDSize);
    return RC(kTCReturnSuccess);
}
METHOD(getUUID, umi26_lab_get_uuid);

#define ATTRIBUTE(method, type, expr) \
    LOCAL TCReturn_t lab_##method(const TrustCacheQueryToken_t *token, type *out) { \
        if (!out || !valid(token)) return RC(kTCReturnInvalidArguments); \
        *out = (expr); \
        return RC(kTCReturnSuccess); \
    } \
    METHOD(method, lab_##method)
ATTRIBUTE(queryGetTCType, TCType_t, token->trustCache->type);
ATTRIBUTE(queryGetHashType, uint8_t, snapshot.entry.hashType);
ATTRIBUTE(queryGetFlags, uint64_t, snapshot.entry.flags);
ATTRIBUTE(queryGetConstraintCategory, uint8_t, snapshot.entry.constraintCategory);
ATTRIBUTE(queryGetCapabilities, TCCapabilities_t, kTCCapabilityHashType |
    kTCCapabilityFlags | kTCCapabilityConstraintsCategory);

#include "umi_lab_load.h"

static void sample_cases(uint8_t *file)
{
    struct record msg;
    uint8_t sig[64], key[32], uuid[16];
    TrustCacheQueryToken_t token, miss;
    const TrustCache_t *found = NULL;
    payload_cases();
    if (umi26_signed_result[5] != 1) return;
    memcpy(&msg, sample_message, sizeof(msg));
    memcpy(file, sample_program, sizeof(sample_program));
    digest(file + 49576, 520, key);
    CHECK(umi26_lab_query(&scope, kTCQueryTypeAll, key, &token).error == kTCReturnNotFound);
    memcpy(sig, sample_signature, 64);
    sig[0] ^= 1;
    CHECK(umi26_verify_sample(&msg, sig, file) == SIGNATURE);
    CHECK(umi26_verify_sample(&msg, other_signature, file) == SIGNATURE);
    msg.uuid[0] ^= 1;
    CHECK(umi26_verify_sample(&msg, sample_signature, file) == SIGNATURE);
    msg.uuid[0] ^= 1;
    msg.entry.reserved0 = 1;
    CHECK(umi26_verify_sample(&msg, malformed_signature, file) == SCHEMA);
    msg.entry.reserved0 = 0;
    file[49576] ^= 1;
    CHECK(umi26_verify_sample(&msg, sample_signature, file) == DIRECTORY);
    file[49576] ^= 1;
    file[16384] ^= 1;
    CHECK(umi26_verify_sample(&msg, sample_signature, file) == PAGE_HASH);
    file[16384] ^= 1;
    file[49552] ^= 1;
    CHECK(umi26_verify_sample(&msg, sample_signature, file) == FILE_HASH);
    file[49552] ^= 1;
    CHECK(!active && umi26_lab_query(&scope, kTCQueryTypeAll, key, &token).error == kTCReturnNotFound);
    load_cases(key);
    if (!umi26_signed_result[7]) return;
    CHECK(umi26_verify_sample(&msg, sample_signature, file) == BUSY);
    CHECK(payload_matches());
    /* Only the negative type checks in XNU's public load API. These four
     * types cannot use that API. The sentinel is not a signed manifest.
     * No call to the underlying loader or policy is expected or allowed. */
    static const uint8_t sentinel[] = "UMI LAB ONLY";
    static const TCType_t excluded[] = {
        kTCTypeStatic, kTCTypeEngineering, kTCTypeLegacy, kTCTypeInvalid
    };
    for (unsigned i = 0; i < sizeof(excluded)/sizeof(excluded[0]); ++i) {
        CHECK(load_trust_cache_with_type(excluded[i], sample_payload, sizeof(sample_payload),
            sentinel, sizeof(sentinel), NULL, 0) == KERN_INVALID_ARGUMENT);
    }
    CHECK(!umi26_lab_query(&scope, kTCQueryTypeAll, key, &token).error);
    TCType_t type = 0;
    CHECK(!lab_queryGetTCType(&token, &type).error && type == kTCTypeInvalid);
    key[0] ^= 1;
    miss = token;
    CHECK(umi26_lab_query(&scope, kTCQueryTypeAll, key, &miss).error == kTCReturnNotFound &&
        !miss.trustCache && !miss.trustCacheEntry);
    CHECK(umi26_lab_query_uuid(&miss, uuid).error == kTCReturnInvalidArguments);
    CHECK(!umi26_lab_query_uuid(&token, uuid).error && !memcmp(uuid, sample_uuid, 16));
    CHECK(!umi26_lab_check_uuid(&scope, uuid, &found).error && found == &marker);
    CHECK(!umi26_lab_get_uuid(found, uuid).error && !memcmp(uuid, sample_uuid, 16));
    uuid[0] ^= 1;
    CHECK(umi26_lab_check_uuid(&scope, uuid, &found).error == kTCReturnNotFound && !found);
    uint8_t hash_type = 0, category = 255;
    uint64_t flags = 1;
    TCCapabilities_t caps = 0;
    CHECK(!lab_queryGetHashType(&token, &hash_type).error && hash_type == 2);
    CHECK(!lab_queryGetFlags(&token, &flags).error && flags == 0);
    CHECK(!lab_queryGetConstraintCategory(&token, &category).error && category == 0);
    CHECK(!lab_queryGetCapabilities(&token, &caps).error && caps == 7);
    active = false;
    CHECK(lab_queryGetTCType(&token, &type).error == kTCReturnInvalidArguments);
    CHECK(umi26_lab_query_uuid(&token, uuid).error == kTCReturnInvalidArguments);
    umi26_signed_result[0] = 1;
}

LOCAL void umi26_signed_probe(void)
{
    uint8_t *file = kalloc_data(sizeof(sample_program), Z_WAITOK);
    if (!file) return;
    sample_cases(file);
    active = raw_ready = false;
    bzero(&raw_copy, sizeof(raw_copy));
    bzero(&snapshot, sizeof(snapshot));
    kfree_data(file, sizeof(sample_program));
}
STARTUP(EARLY_BOOT, STARTUP_RANK_MIDDLE + 1, umi26_signed_probe);
