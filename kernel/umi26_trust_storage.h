/* UMI RAM experiment, included once in the non-monitor storage branch.
 * Reserve one aligned cache line for mutable state. The declared type stays
 * at offset zero. No change to registration, initialization or validation.
 * See docs/ram-trust-storage.md for the upstream observation and limits. */
_Static_assert(sizeof(TrustCacheMutableRuntime_t) == 8, "review mutable runtime ABI");
static union {
    TrustCacheMutableRuntime_t value;
    unsigned char capacity[64];
} umi26_trust_workspace __attribute__((aligned(64), used));
_Static_assert(sizeof(umi26_trust_workspace) == 64, "unexpected runtime storage");
