/* Single-use UMI diagnostic. Core 0 alone runs the menu and firmware services.
 * No kernel, UFS, persistent logging, timer interrupt or shared stack. */
#ifndef UMI26_CORE7_H
#define UMI26_CORE7_H
#define UMI26_TARGET 0x700ULL
enum umi26_probe_state {
    C7_WAIT, C7_OK, C7_ENV, C7_BUSY, C7_REFUSED, C7_TIMEOUT,
    C7_INVALID, C7_OFF_FAILED, C7_QUERY_FAILED
};
struct umi26_probe {
    unsigned status, core, level, granule, code;
};
static struct umi26_probe umi26_result7 = {
    C7_WAIT, UMI26_UNKNOWN, UMI26_UNKNOWN, UMI26_UNKNOWN, 0
};
struct umi26_reply {
    uint64_t mpidr, el, mmfr, cookie, off_returned, isar1, pad[10];
};
_Static_assert(sizeof(struct umi26_reply) == 128, "dedicated mailbox cache lines");
_Static_assert(__builtin_offsetof(struct umi26_reply, isar1) == 40, "secondary feature offset");
_Alignas(128) volatile struct umi26_reply umi26_reply7;

#ifdef UMI26_FEATURES
/* Only the four ID_AA64ISAR1_EL1 feature fields. Zero means "not reported"
 * here. This does not test instruction access, keys or the other CPUs. */
static unsigned umi26_feature0 = UMI26_UNKNOWN, umi26_feature7 = UMI26_UNKNOWN;
static unsigned umi26_isar1_flags(uint64_t v)
{
    if (v == ~(uint64_t)0) return UMI26_UNKNOWN;
    unsigned address = ((v >> 4) & 255) != 0;   /* APA, API */
    unsigned generic = ((v >> 24) & 255) != 0;  /* GPA, GPI */
    return address | (generic << 1);
}
#endif

#ifndef UMI26_MODEL
/* PSCI starts a secondary with translation off. No stack, calls, pointers
 * supplied by the firmware, or accesses outside our dedicated reply area.
 * Publish the request cookie last, then request power-off on this CPU only. */
extern void umi26_entry7(void);
extern void umi26_end7(void);
__asm__(".text\n"
        ".balign 128\n"
        ".globl umi26_entry7\n"
        "umi26_entry7:\n"
        "msr daifset, #15\n"
        "adrp x9, umi26_reply7\n"
        "add x9, x9, :lo12:umi26_reply7\n"
        "mrs x10, mpidr_el1\n"
        "mrs x11, CurrentEL\n"
        "mrs x12, id_aa64mmfr0_el1\n"
        "stp x10, x11, [x9]\n"
        "str x12, [x9, #16]\n"
#ifdef UMI26_FEATURES
        "mrs x13, id_aa64isar1_el1\n"
        "str x13, [x9, #40]\n"
#endif
        "dsb sy\n"
        "str x0, [x9, #24]\n"
        "dsb sy\n"
        "sev\n"
        "movz x0, #2\n"
        "movk x0, #0x8400, lsl #16\n"
        "mov x1, xzr\n"
        "mov x2, xzr\n"
        "mov x3, xzr\n"
        "smc #0\n"
        "adrp x9, umi26_reply7\n"
        "add x9, x9, :lo12:umi26_reply7\n"
        "mov x10, #1\n"
        "str x10, [x9, #32]\n"
        "dsb sy\n"
        "sev\n"
        "1: wfe\n"
        "b 1b\n"
        ".globl umi26_end7\n"
        "umi26_end7:\n");

/* Reject non-identity PE mappings. Restore PAR_EL1 following the lookup. */
static int umi26_identity7(uint64_t va, int write)
{
    uint64_t par, saved = READ_SYSREG(PAR_EL1);
    if (write)
        __asm__ volatile("at s1e1w, %0" :: "r"(va) : "memory");
    else
        __asm__ volatile("at s1e1r, %0" :: "r"(va) : "memory");
    __asm__ volatile("isb" ::: "memory");
    par = READ_SYSREG(PAR_EL1);
    __asm__ volatile("msr par_el1, %0\nisb" :: "r"(saved) : "memory");
    return !(par & 1) && (par & 0x0000fffffffff000ULL) == (va & ~4095ULL);
}

static int umi26_prepare7(void)
{
    uint64_t pc = (uintptr_t)umi26_entry7, end = (uintptr_t)umi26_end7;
    uint64_t mem = (uintptr_t)&umi26_reply7;
    uint64_t line = 4ULL << ((READ_SYSREG(CTR_EL0) >> 16) & 15);
    if (PLAT != &platform_umi || PLAT->psci_hvc || PLAT->core_shift != 8 ||
        PLAT->cores != 8 || line > 128 || line < 16 || (mem & 127) ||
        end <= pc || end - pc > 128 || (pc & 127) ||
        !umi26_identity7(pc, 0) || !umi26_identity7(mem, 1)) return 0;
    umi26_reply7.cookie = 0;
    umi26_reply7.off_returned = 0;
#ifdef UMI26_FEATURES
    umi26_reply7.isar1 = ~(uint64_t)0;
#endif
    __asm__ volatile("dsb sy" ::: "memory");
    clean_dcache(mem, mem + sizeof(umi26_reply7));
    clean_dcache(pc, end);
    return 1;
}

static void umi26_refresh7(void)
{
    uint64_t line = 4ULL << ((READ_SYSREG(CTR_EL0) >> 16) & 15);
    for (uint64_t n = 0; n < sizeof(umi26_reply7); n += line)
        __asm__ volatile("dc ivac, %0" :: "r"((uintptr_t)&umi26_reply7 + n) : "memory");
    __asm__ volatile("dsb sy" ::: "memory");
}

static void umi26_pause7(void)
{
    wdt_pet();
    BS->stall(1000);
}
#endif

static int umi26_state7(void)
{
    return (int32_t)psci_call(PSCI_AFFINITY_INFO, UMI26_TARGET, 0, 0);
}

static void umi26_probe7(void)
{
    struct umi26_probe *r = &umi26_result7;
    if (r->status != C7_WAIT) return;
#ifdef UMI26_FEATURES
    umi26_feature0 = umi26_feature7 = UMI26_UNKNOWN;
#endif
    r->status = C7_ENV;
    if (umi26_snapshot.core != 0 || umi26_snapshot.level != 1 ||
        READ_SYSREG(CNTFRQ_EL0) != 19200000 || !umi26_prepare7()) return;
#ifdef UMI26_FEATURES
    umi26_feature0 = umi26_isar1_flags(READ_SYSREG(ID_AA64ISAR1_EL1));
#endif
    int state = umi26_state7();
    if (state != 1) {
        r->status = state == 0 || state == 2 ? C7_BUSY : C7_QUERY_FAILED;
        r->code = state < 0 ? 0u - (unsigned)state : (unsigned)state;
        return;
    }
    uint64_t start = READ_SYSREG(CNTVCT_EL0);
    uint64_t cookie = (start & 0x7fffffffULL) | 0x80000000ULL;
    int rc = (int32_t)psci_call(PSCI_CPU_ON, UMI26_TARGET, (uintptr_t)umi26_entry7, cookie);
    if (rc != 0) {
        r->status = C7_REFUSED;
        r->code = rc < 0 ? 0u - (unsigned)rc : (unsigned)rc;
        return;
    }
    r->status = C7_TIMEOUT;
    /* Two independent bounds in case the virtual counter stalls. */
    for (unsigned i = 0; i < 2000 && READ_SYSREG(CNTVCT_EL0) - start < 38400000; ++i) {
        umi26_pause7();
        umi26_refresh7();
        uint64_t answer = umi26_reply7.cookie;
        if (!answer) continue;
        if (answer != cookie) { r->status = C7_INVALID; return; }
        uint64_t affinity = umi26_reply7.mpidr & 0xff00ffffffULL;
        unsigned granule = (umi26_reply7.mmfr >> 20) & 15;
        r->core = (!(affinity & 255) && (affinity >> 8) < 8) ? affinity >> 8 : UMI26_UNKNOWN;
        r->level = (umi26_reply7.el >> 2) & 3;
        r->granule = granule <= 2 ? granule : UMI26_UNKNOWN;
        r->status = C7_OFF_FAILED;
        if (umi26_reply7.off_returned) return;
        state = umi26_state7();
        if (state == 1) {
            r->status = affinity == UMI26_TARGET && umi26_reply7.el == 4 &&
                        (granule == 1 || granule == 2) ? C7_OK : C7_INVALID;
#ifdef UMI26_FEATURES
            if (r->status == C7_OK)
                umi26_feature7 = umi26_isar1_flags(umi26_reply7.isar1);
#endif
            return;
        }
        if (state != 0 && state != 2) {
            r->status = C7_QUERY_FAILED;
            r->code = state < 0 ? 0u - (unsigned)state : (unsigned)state;
            return;
        }
    }
}
#endif
