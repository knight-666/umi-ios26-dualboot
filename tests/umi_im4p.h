/* QEMU-only, fixed synthetic IM4P subset. A decoded object is invalid for
 * trust decisions, regardless of the outcome of the separate lab check. */
#if !defined(UMI26_QEMU_VIRT) || !defined(ARM64_BOARD_CONFIG_UMI)
#error "UMI virt test only"
#endif
#define MODULE_BYTES (sizeof(TrustCacheModule2_t) + sizeof(TrustCacheEntry2_t))
#define CAPS (kTCCapabilityHashType | kTCCapabilityFlags | kTCCapabilityConstraintsCategory)
_Static_assert(sizeof(struct record) - __builtin_offsetof(struct record, version) == MODULE_BYTES,
    "review test record layout");
_Static_assert(sizeof(sample_payload) == 75, "unexpected lab payload");

static bool module_format(const uint8_t *bytes, size_t length)
{
    if (!bytes || length != MODULE_BYTES) return false;
    const TrustCacheModule2_t *module = (const void *)bytes;
    const TrustCacheEntry2_t *item = (const void *)(bytes + sizeof(*module));
    return module->version == kTCVersion2 && module->numEntries == 1 &&
        item->hashType == 2 && !item->flags && !item->constraintCategory && !item->reserved0;
}

LOCAL TCReturn_t
umi26_lab_construct(TrustCache_t *out, const uint8_t *bytes, size_t size)
{
    if (!out) return buildTCRet(kTCComponentConstructInvalid, kTCReturnInvalidArguments, 0);
    *out = (TrustCache_t){ .type = kTCTypeInvalid };
    if (!module_format(bytes, size))
        return buildTCRet(kTCComponentConstructInvalid, kTCReturnInvalidModule, 0);
    out->moduleSize = size;
    out->module = (const void *)bytes;
    return buildTCRet(kTCComponentConstructInvalid, kTCReturnSuccess, 0);
}
METHOD(constructInvalid, umi26_lab_construct);

/* Only four short-form DER fields. No encryption, compression, nested
 * containers, or manifest. Every length must fit in its immediate parent. */
struct field {
    const uint8_t *bytes;
    size_t size;
};

static bool take_field(struct field *input, uint8_t tag, struct field *value)
{
    if (input->size < 2 || input->bytes[0] != tag) return false;
    size_t n = input->bytes[1];
    if (n >= 128 || n > input->size - 2) return false;
    *value = (struct field){ input->bytes + 2, n };
    input->bytes += n + 2;
    input->size -= n + 2;
    return true;
}

static bool take_name(struct field *input, const char *name, size_t length)
{
    struct field text;
    return take_field(input, 0x16, &text) && text.size == length &&
        !memcmp(text.bytes, name, length);
}

LOCAL TCReturn_t
umi26_lab_extract(TrustCache_t *out, const uint8_t *data, size_t size)
{
    if (!out) return buildTCRet(kTCComponentExtractModule, kTCReturnInvalidArguments, 0);
    *out = (TrustCache_t){ .type = kTCTypeInvalid };
    struct field input = { data, size }, sequence, raw;
    if (!data || !take_field(&input, 0x30, &sequence) || input.size ||
        !take_name(&sequence, "IM4P", 4) || !take_name(&sequence, "umil", 4) ||
        !take_name(&sequence, "UMI26 LAB", 9) ||
        !take_field(&sequence, 0x04, &raw) || sequence.size)
        return buildTCRet(kTCComponentExtractModule, kTCReturnInvalidModule, 0);
    return umi26_lab_construct(out, raw.bytes, raw.size);
}
METHOD(extractModule, umi26_lab_extract);

static bool decoded(const TrustCache_t *object)
{
    return object && object->type == kTCTypeInvalid && !object->next && !object->prev &&
        module_format((const void *)object->module, object->moduleSize);
}

LOCAL TCReturn_t
umi26_lab_get_module(const TrustCache_t *object, const uint8_t **bytes, size_t *length)
{
    if (bytes) *bytes = NULL;
    if (length) *length = 0;
    if (!bytes || !length || !decoded(object))
        return buildTCRet(kTCComponentGetModule, kTCReturnInvalidArguments, 0);
    *bytes = (const void *)object->module;
    *length = object->moduleSize;
    return buildTCRet(kTCComponentGetModule, kTCReturnSuccess, 0);
}
METHOD(getModule, umi26_lab_get_module);

LOCAL TCReturn_t
umi26_lab_caps(const TrustCache_t *object, TCCapabilities_t *out)
{
    if (out) *out = kTCCapabilityNone;
    if (!out || !decoded(object))
        return buildTCRet(kTCComponentModuleCapabilities, kTCReturnInvalidArguments, 0);
    *out = CAPS;
    return buildTCRet(kTCComponentModuleCapabilities, kTCReturnSuccess, 0);
}
METHOD(getCapabilities, umi26_lab_caps);

/* Match a borrowed, still-live view to the in-memory signed test record.
 * Never persist the view or use this to authorize code execution. */
LOCAL bool umi26_lab_match(const TrustCache_t *object)
{
    const uint8_t *bytes;
    size_t length;
    if (umi26_lab_get_module(object, &bytes, &length).error) return false;
    const uint8_t *expected = (const uint8_t *)&snapshot + __builtin_offsetof(struct record, version);
    return active && length == MODULE_BYTES && !memcmp(bytes, expected, length);
}

static void payload_cases(void)
{
    TrustCache_t parsed;
    TCCapabilities_t caps = 0;
    const uint8_t *bytes = NULL;
    size_t length = 0;
    CHECK(!umi26_lab_extract(&parsed, sample_payload, sizeof(sample_payload)).error);
    CHECK(parsed.type == kTCTypeInvalid && !umi26_lab_match(&parsed));
    CHECK(!umi26_lab_caps(&parsed, &caps).error && caps == CAPS);
    CHECK(!umi26_lab_get_module(&parsed, &bytes, &length).error);
    CHECK(length == MODULE_BYTES && !memcmp(bytes, sample_message + 80, length));

    /* No successful parse may survive a subsequent failure in the same output. */
    uint8_t buf[sizeof(sample_payload) + 1] = {0};
    memcpy(buf, sample_payload, sizeof(sample_payload));
    CHECK(umi26_lab_extract(&parsed, buf, sizeof(buf) - 2).error == kTCReturnInvalidModule);
    CHECK(umi26_lab_get_module(&parsed, &bytes, &length).error && !bytes && !length);
    CHECK(umi26_lab_caps(&parsed, &caps).error && !caps);
    CHECK(umi26_lab_extract(&parsed, buf, sizeof(buf)).error == kTCReturnInvalidModule);

    /* Wrong sequence, non-canonical length, magic, type, description,
     * payload tag, payload length and five malformed module fields. */
    static const uint8_t offsets[] = {0, 1, 4, 10, 16, 25, 26, 27, 47, 71, 72, 74};
    for (unsigned i = 0; i < sizeof(offsets); ++i) {
        uint8_t offset = offsets[i];
        uint8_t saved = buf[offset];
        buf[offset] ^= offset == 1 ? 0x80 : 1;
        CHECK(umi26_lab_extract(&parsed, buf, sizeof(sample_payload)).error == kTCReturnInvalidModule);
        CHECK(parsed.type == kTCTypeInvalid && !parsed.module && !parsed.moduleSize);
        buf[offset] = saved;
    }
    CHECK(!active);
    umi26_signed_result[5] = 1;
}

static bool payload_matches(void)
{
    TrustCache_t object;
    uint8_t altered[sizeof(sample_payload)];
    memcpy(altered, sample_payload, sizeof(altered));
    /* Change only the CDHash. It is parseable but not covered by the signature. */
    altered[51] ^= 1;
    if (umi26_lab_extract(&object, altered, sizeof(altered)).error ||
        umi26_lab_match(&object)) return false;
    if (umi26_lab_extract(&object, sample_payload, sizeof(sample_payload)).error ||
        !umi26_lab_match(&object)) return false;
    return object.type == kTCTypeInvalid;
}
#undef MODULE_BYTES
#undef CAPS
