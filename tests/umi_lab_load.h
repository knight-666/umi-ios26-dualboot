/* QEMU loopback only. These local functions accept only the test scope and
 * invalid type. Neither returns an object suitable for a system trust list. */
#if !defined(UMI26_QEMU_VIRT) || !defined(ARM64_BOARD_CONFIG_UMI)
#error "UMI virt test only"
#endif
enum { RAW_LEN = 48, HEADER_LEN = 8, BUNDLE_LEN = HEADER_LEN + RAW_LEN };
_Static_assert(sizeof(DTTrustCacheRange) == 16 && sizeof(trust_cache_offsets_t) == 4,
    "review XNU range and offset table");
static uint8_t raw_copy[RAW_LEN];
struct lab_proof {
    struct record message;
    uint8_t signature[64];
};
_Static_assert(sizeof(struct lab_proof) == 192, "review lab proof");

#define LOAD_RC(code) buildTCRet(kTCComponentLoad, code, 0)
LOCAL __attribute__((used)) TCReturn_t
umi26_lab_load(TrustCacheRuntime_t *rt, TCType_t type, TrustCache_t *out,
    uintptr_t payload, size_t length, uintptr_t proof, size_t proof_length)
{
    if (rt != &scope || type != kTCTypeInvalid || !out || !payload ||
        length != sizeof(sample_payload) || !proof || proof_length != sizeof(struct lab_proof))
        return LOAD_RC(kTCReturnInvalidArguments);
    if (active) return LOAD_RC(kTCReturnDuplicate);

    struct lab_proof copy;
    TrustCache_t parsed;
    memcpy(&copy, (const void *)proof, sizeof(copy));
    if (umi26_lab_extract(&parsed, (const void *)payload, length).error ||
        parsed.moduleSize != RAW_LEN ||
        memcmp(parsed.module, (const uint8_t *)&copy.message + 80, RAW_LEN))
        return LOAD_RC(kTCReturnInvalidModule);
    if (umi26_verify_sample(&copy.message, copy.signature, sample_program) != GOOD)
        return LOAD_RC(kTCReturnNotPermitted);
    *out = (TrustCache_t){ .type = kTCTypeInvalid, .moduleSize = RAW_LEN,
        .module = (const void *)((const uint8_t *)&snapshot + 80) };
    return LOAD_RC(kTCReturnSuccess);
}
METHOD(load, umi26_lab_load);
#undef LOAD_RC

#define RAW_RC(code) buildTCRet(kTCComponentLoadModule, code, 0)
LOCAL __attribute__((used)) TCReturn_t
umi26_lab_load_module(TrustCacheRuntime_t *rt, TCType_t type, TrustCache_t *out,
    uintptr_t data, size_t length)
{
    if (rt != &scope || type != kTCTypeInvalid || !out || !data || length != RAW_LEN)
        return RAW_RC(kTCReturnInvalidArguments);
    if (!active) return RAW_RC(kTCReturnNotPermitted);
    if (raw_ready) return RAW_RC(kTCReturnDuplicate);
    uint8_t bytes[RAW_LEN];
    memcpy(bytes, (const void *)data, sizeof(bytes));
    if (!module_format(bytes, sizeof(bytes)) || memcmp(bytes, (const uint8_t *)&snapshot + 80, RAW_LEN))
        return RAW_RC(kTCReturnInvalidModule);
    memcpy(raw_copy, bytes, sizeof(bytes));
    *out = (TrustCache_t){ .type = kTCTypeInvalid, .moduleSize = RAW_LEN,
        .module = (const void *)raw_copy };
    raw_ready = true;
    return RAW_RC(kTCReturnSuccess);
}
METHOD(loadModule, umi26_lab_load_module);
#undef RAW_RC

/* Validate the private range against the actual property in wired memory.
 * Never dereference an address obtained from an unverified descriptor. */
LOCAL const uint8_t *
umi26_lab_range(const DTTrustCacheRange *range, const uint8_t *bytes, size_t length)
{
    if (length != BUNDLE_LEN || range->length != length || !range->paddr ||
        range->paddr != ml_vtophys((vm_offset_t)bytes) ||
        range->paddr + length - 1 != ml_vtophys((vm_offset_t)(bytes + length - 1)))
        return NULL;
    const trust_cache_offsets_t *table = (const void *)bytes;
    if (table->num_caches != 1 || table->offsets[0] != HEADER_LEN) return NULL;
    return bytes + HEADER_LEN;
}

LOCAL const uint8_t *umi26_lab_handoff(void)
{
    DTEntry map;
    const void *desc, *bytes;
    unsigned n, size;
    if (SecureDTLookupEntry(NULL, "/chosen/memory-map", &map) != kSuccess ||
        SecureDTGetProperty(map, "TrustCache", &desc, &n) == kSuccess ||
        SecureDTGetProperty(map, "UMI-Lab-Range", &desc, &n) != kSuccess ||
        n != sizeof(DTTrustCacheRange) ||
        SecureDTGetProperty(map, "UMI-Lab-Bytes", &bytes, &size) != kSuccess)
        return NULL;
    DTTrustCacheRange range;
    memcpy(&range, desc, sizeof(range));
    const uint8_t *raw = umi26_lab_range(&range, bytes, size);
    if (!raw) return NULL;
    range.paddr++;
    if (umi26_lab_range(&range, bytes, size)) return NULL;
    range.paddr--;
    range.length--;
    if (umi26_lab_range(&range, bytes, size)) return NULL;
    return raw;
}

static void load_cases(const uint8_t *key)
{
    TrustCache_t packet = { .type = kTCTypeInvalid }, module = packet;
    TrustCacheQueryToken_t token;
    const uint8_t *raw = umi26_lab_handoff();
    CHECK(raw);
    uint8_t payload[sizeof(sample_payload)], changed[RAW_LEN];
    struct lab_proof proof;
    memcpy(payload, sample_payload, sizeof(payload));
    memcpy(&proof.message, sample_message, sizeof(proof.message));
    memcpy(proof.signature, sample_signature, sizeof(proof.signature));
    memcpy(changed, raw, sizeof(changed));
    changed[24] ^= 1;
#define PACKET(kind, size) umi26_lab_load(&scope, kind, &packet, (uintptr_t)payload, \
    sizeof(payload), (uintptr_t)&proof, size).error
#define RAW(kind, src, len) umi26_lab_load_module(&scope, kind, &module, (uintptr_t)src, len).error
    CHECK(RAW(kTCTypeInvalid, raw, RAW_LEN) == kTCReturnNotPermitted);
    CHECK(PACKET(kTCTypeStatic, sizeof(proof)) == kTCReturnInvalidArguments);
    CHECK(PACKET(kTCTypeInvalid, sizeof(proof)-1) == kTCReturnInvalidArguments);
    payload[51] ^= 1;
    CHECK(PACKET(kTCTypeInvalid, sizeof(proof)) == kTCReturnInvalidModule);
    payload[51] ^= 1;
    proof.signature[0] ^= 1;
    CHECK(PACKET(kTCTypeInvalid, sizeof(proof)) == kTCReturnNotPermitted);
    proof.signature[0] ^= 1;
    CHECK(!packet.module && !active && !raw_ready);
    CHECK(PACKET(kTCTypeInvalid, sizeof(proof)) == kTCReturnSuccess);
    CHECK(PACKET(kTCTypeInvalid, sizeof(proof)) == kTCReturnDuplicate);
    bzero(payload, sizeof(payload));
    bzero(&proof, sizeof(proof));
    CHECK(decoded(&packet) && !memcmp(packet.module, sample_message + 80, RAW_LEN));
    umi26_signed_result[6] = 1;
    CHECK(RAW(kTCTypeStatic, raw, RAW_LEN) == kTCReturnInvalidArguments);
    CHECK(RAW(kTCTypeInvalid, raw, RAW_LEN-1) == kTCReturnInvalidArguments);
    CHECK(RAW(kTCTypeInvalid, changed, RAW_LEN) == kTCReturnInvalidModule);
    CHECK(!module.module && !raw_ready);
    CHECK(umi26_lab_query(&scope, kTCQueryTypeAll, key, &token).error == kTCReturnNotFound);
    unsigned result = RAW(kTCTypeInvalid, raw, RAW_LEN);
    if (result == kTCReturnInvalidModule) {
        const TrustCache_t *found = NULL;
        CHECK(!module.module && !raw_ready && memcmp(raw, packet.module, RAW_LEN));
        CHECK(umi26_lab_query(&scope, kTCQueryTypeAll, key, &token).error == kTCReturnNotFound);
        CHECK(umi26_lab_check_uuid(&scope, sample_uuid, &found).error == kTCReturnNotFound && !found);
        umi26_signed_result[0] = 2; /* observed disagreement, no publication */
        return;
    }
    CHECK(result == kTCReturnSuccess);
    CHECK(RAW(kTCTypeInvalid, changed, RAW_LEN) == kTCReturnDuplicate);
    CHECK(decoded(&module) && (const void *)module.module != raw &&
        !memcmp(module.module, packet.module, RAW_LEN));
    umi26_signed_result[7] = 1;
#undef PACKET
#undef RAW
}
