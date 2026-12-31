/* M12 through M18. A single build-time ARM64 image is run in an exclusively
 * claimed 2 GiB window. No address, bytes or commands from USB. */
#ifndef UMI26_M12_H
#define UMI26_M12_H
#include "umi26_memory.h"
#include "umi26_cache.h"
#include "m12-config.h"
#if defined(UMI26_M12_VIRT) != M12_VIRTUAL
#error "M12 kernel and loader targets disagree"
#endif
#ifdef UMI26_M12_VIRT
#define M12_CORE 7ULL
#define M12_CHECK_CORE "cmp x11, #7\n"
#define M12_PSCI "hvc #0\n"
#else
#include "umi26_seed.h"
#define M12_CORE 0x700ULL
#define M12_CHECK_CORE "cmp x11, #0x700\n"
#define M12_PSCI "smc #0\n"
#endif
#define M12_LOAD 0x103000000ULL
#define M12_SIZE 0x1000000ULL
#define M12_ARGS 0x103ffc000ULL
#define M12_TOP (M12_ARGS + UMI26_PAGE_BYTES)
#define M12_TREE (M12_ARGS - UMI26_DT_BYTES)
#define M12_LIMIT (UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE - UMI26_LOG_BYTES)
#define M12_IN(p,n) ((p) >= M12_LOAD && (p) <= M12_TREE - (n))
_Static_assert(M12_TOP == M12_LOAD + M12_SIZE &&
    M12_IN(M12_ENTRY, 4) && M12_IN(M12_LIVE, 266) && M12_IN(M12_OFF, 8) &&
    M12_IN(M12_IRQ, 4) && M12_IN(M12_COUNT, 8) && M12_IN(M12_TTEP, 8) &&
    M12_IN(M12_BOOT, 32768) && M12_SEED >= M12_TREE && M12_SEED <= M12_ARGS - 256,
    "M12 image bounds");

static unsigned umi26_memory_result = M7_NOT_RUN, m12_stage;
#if (defined(UMI26_M13) || defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)) != defined(M12_SAMPLE)
#error "Mismatch between the XNU profile and its EFI supervisor"
#endif
#if defined(UMI26_M15) != defined(M12_PULSES)
#error "M15 needs its own pulse window"
#endif
#if (defined(UMI26_M17) + defined(UMI26_M18)) != defined(M12_ROUNDS)
#error "Scheduler trial needs its own scheduler records"
#endif
#ifdef M12_ROUNDS
#if (defined(UMI26_M17) && M12_PROFILE != 17) || (defined(UMI26_M18) && M12_PROFILE != 18) || \
     defined(UMI26_M13) || defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16)
#error "Each profile requires an isolated scheduler image"
#endif
#include "umi26_m16_check.h"
#ifdef UMI26_M18
#include "umi26_m18_check.h"
#define sched_count m18_count
#define sched_stats m18_stats
#define sched_monitored m18_monitored
#define sched_accept m18_accept
#define sched_result m18_result
#define sched_expired m18_expired
#define SCHED_TOTAL M18_TOTAL
#define SCHED_RATE M18_RATE
#else
#include "umi26_m17_check.h"
#define sched_count m17_count
#define sched_stats m17_stats
#define sched_monitored m17_monitored
#define sched_accept m17_accept
#define sched_result m17_result
#define sched_expired m17_expired
#define SCHED_TOTAL M17_TOTAL
#define SCHED_RATE M17_RATE
#endif
_Static_assert(M12_IN(M12_SAMPLE, 64) && !(M12_SAMPLE & 127) &&
    M12_IN(M12_ROUNDS, SCHED_TOTAL * 64) && !(M12_ROUNDS & 127) &&
    (M12_ROUNDS + SCHED_TOTAL * 64 <= M12_SAMPLE || M12_SAMPLE + 128 <= M12_ROUNDS),
    "Scheduler bounds");
static unsigned sched_count, sched_bad;
static struct sched_stats sched_stats;
static uint64_t sched_seen[SCHED_TOTAL][8];
static uint64_t sched_monitored;
#elif defined(UMI26_M16)
#if M12_PROFILE != 16 || defined(UMI26_M13) || defined(UMI26_M14) || defined(UMI26_M15)
#error "M16 requires an isolated scheduler image"
#endif
#include "umi26_m16_check.h"
_Static_assert(M12_IN(M12_SAMPLE, 64) && !(M12_SAMPLE & 127), "M16 record bounds");
static unsigned m16_count;
#elif defined(UMI26_M15)
#if M12_PROFILE != 15 || defined(UMI26_M13) || defined(UMI26_M14)
#error "M15 requires the repeated timer profile"
#endif
#include "umi26_m14_check.h"
#include "umi26_m15_check.h"
_Static_assert(M12_IN(M12_SAMPLE, 64) && !(M12_SAMPLE & 127) &&
    M12_IN(M12_PULSES, 768) && !(M12_PULSES & 127) &&
    (M12_PULSES + 768 <= M12_SAMPLE || M12_SAMPLE + 128 <= M12_PULSES), "M15 records");
static unsigned m15_count;
static uint64_t m15_seen[5][8];
#elif defined(UMI26_M14)
#if M12_PROFILE != 14 || defined(UMI26_M13)
#error "M14 requires the one-shot timer profile"
#endif
#include "umi26_m14_check.h"
_Static_assert(M12_IN(M12_SAMPLE, 64) && !(M12_SAMPLE & 127), "M14 record bounds");
static unsigned m14_count;
#elif defined(UMI26_M13)
#include "umi26_m13_check.h"
_Static_assert(M12_IN(M12_SAMPLE, 64) && !(M12_SAMPLE & 127), "M13 record bounds");
static unsigned m13_flags;
#endif
extern const uint8_t m12_blob[], m12_end[];
extern void m12_entry(void), m12_stub_end(void);

/* The firmware enters with translation off. CPU 7 gets only fixed addresses.
 * Leave local vectors until XNU installs its early exception vectors. */
__asm__(".section .rdata,\"dr\"\n.balign 16\n.globl m12_blob\nm12_blob:\n"
        ".incbin \"m12.bin\"\n.globl m12_end\nm12_end:\n"
        ".text\n.balign 2048\n.globl m12_entry\nm12_entry:\n"
        "msr daifset, #15\nadr x11, 2f\nmsr vbar_el1, x11\nisb\n"
        "mrs x11, CurrentEL\ncmp x11, #4\nb.ne 1f\n"
        "mrs x11, mpidr_el1\nubfx x12, x11, #32, #8\ncbnz x12, 1f\n"
        "ubfx x11, x11, #0, #24\n" M12_CHECK_CORE "b.ne 1f\n"
        "mrs x11, sctlr_el1\ntbnz x11, #0, 1f\n"
        "bic x11, x11, #4\nbic x11, x11, #0x1000\nmsr sctlr_el1, x11\n"
        "mrs x11, cpacr_el1\norr x11, x11, #0x300000\nmsr cpacr_el1, x11\n"
        "isb\nic iallu\ndsb sy\nisb\n"
        "adr x11, 3f\nldp x9, x0, [x11]\nbr x9\n"
        ".balign 8\n3:\n" M12_PC_WORD ".quad 0x103ffc000\n"
        "1: mov x0, #2\nmovk x0, #0x8400, lsl #16\n"
        "mov x1, xzr\nmov x2, xzr\nmov x3, xzr\n" M12_PSCI
        "4: wfe\nb 4b\n"
        ".balign 2048\n2:\n.rept 16\nb 1b\n.balign 128\n.endr\n"
        ".globl m12_stub_end\nm12_stub_end:\n");

static void m12_pet(void)
{
#ifndef UMI26_M12_VIRT
    wdt_pet();
#endif
}
static int m12_state(void)
{
    return (int32_t)psci_call(0xc4000004, M12_CORE, 0, 0);
}

static int m12_ready(void)
{
    uint64_t start = (uintptr_t)m12_entry, mmfr = READ_SYSREG(ID_AA64MMFR0_EL1);
    unsigned granule = (mmfr >> 20) & 15;
#ifndef UMI26_M12_VIRT
    if (PLAT != &platform_umi || PLAT->psci_hvc || PLAT->core_shift != 8 ||
        PLAT->cores != 8) return 0;
#endif
    if ((READ_SYSREG(MPIDR_EL1) & 0xff00ffffffULL) || READ_SYSREG(CurrentEL) != 4 ||
        READ_SYSREG(CNTFRQ_EL0) != 19200000 || m8_line() < 16 || m8_line() > 128 ||
        (granule != 1 && granule != 2) || !(mmfr & 15) ||
        (start & 2047) || (uintptr_t)m12_stub_end - start != 4096 ||
        !m8_identity(start, 0) || !m8_identity(start + 4095, 0)) return 0;
    m8_sync(start, 4096, 0);
    return 1;
}

static uint64_t m12_read64(uint64_t addr)
{
    m8_sync(addr & ~127ULL, 128, 0);
    return *(volatile uint64_t *)addr;
}
static uint32_t m12_read32(uint64_t addr)
{
    m8_sync(addr & ~127ULL, 128, 0);
    return *(volatile uint32_t *)addr;
}

#ifdef UMI26_M15
#define M15_REPLY (M12_PULSES + 5 * 128)
static void m15_poll(void)
{
    unsigned i = m15_count;
    if (i >= 5) return;
    volatile uint64_t *slot = (volatile uint64_t *)(M12_PULSES + i * 128);
    m8_sync((uintptr_t)slot, 128, 1);
    if (slot[0] != i + 1) return;
    __asm__ volatile("dmb ishld" ::: "memory");
    for (unsigned j = 0; j < 8; ++j) m15_seen[i][j] = slot[j];
    uint64_t end = i ? m15_seen[i - 1][1] + m15_seen[i - 1][2] : 0;
    if (!m15_record(m15_seen[i], i + 1, end)) return;
#if defined(UMI26_M12_VIRT) && defined(M15_WITHHOLD_ACK)
    if (i == 2) return;
#endif
    *(volatile uint64_t *)M15_REPLY = i + 1;
    m8_sync(M15_REPLY, 128, 0);
    m15_count = i + 1;
}
static unsigned m15_verify(const uint64_t *r)
{
    unsigned status = m15_decode(r, m12_stage, m12_read64(M12_COUNT), m15_count,
                                 m12_read64(M15_REPLY), m15_seen[4][2]);
    if (status) return status;
    m8_sync(M12_PULSES, 5 * 128, 1);
    for (unsigned i = 0; i < 5; ++i) {
        volatile uint64_t *slot = (volatile uint64_t *)(M12_PULSES + i * 128);
        for (unsigned j = 0; j < 8; ++j)
            if (slot[j] != m15_seen[i][j]) return 25;
    }
    return 0;
}
#endif

#ifdef M12_ROUNDS
static void sched_poll(uint64_t start)
{
    while (sched_count < SCHED_TOTAL && !sched_bad) {
        unsigned i = sched_count;
        uintptr_t address = M12_ROUNDS + i * 64;
        volatile uint64_t *slot = (volatile uint64_t *)address;
        m8_sync(address & ~127ULL, 128, 1);
        uint64_t seq = slot[0];
        if (!seq) break;
        __asm__ volatile("dmb ishld" ::: "memory");
        for (unsigned j = 0; j < 8; ++j) sched_seen[i][j] = slot[j];
        if (seq != i + 1 || !sched_accept(&sched_stats, sched_seen[i], i, start, READ_SYSREG(CNTVCT_EL0))) {
            sched_bad = 1;
            break;
        }
        ++sched_count;
    }
}

static unsigned sched_verify(uint64_t start, const uint64_t *summary)
{
    if (m12_stage == 6) sched_poll(start);
    sched_monitored = READ_SYSREG(CNTVCT_EL0) - start;
    if (sched_bad) return 27;
    /* Re-read even the unused tail after shutdown. No stale slot is valid. */
    m8_sync(M12_ROUNDS, SCHED_TOTAL * 64, 1);
    for (unsigned i = 0; i < SCHED_TOTAL; ++i) {
        volatile uint64_t *p = (volatile uint64_t *)(M12_ROUNDS + i * 64);
        for (unsigned j = 0; j < 8; ++j)
            if (p[j] != sched_seen[i][j]) return m12_stage == 6 ? 27 : 15;
    }
    return sched_result(&sched_stats, summary, m12_stage, sched_count, m12_read64(M12_COUNT), sched_monitored);
}
#endif

#if defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
#define m12_progress_ok m16_progress_ok
#define m12_finished m16_finished
#elif defined(UMI26_M14) || defined(UMI26_M15)
#define m12_progress_ok m14_progress_ok
#define m12_finished m14_finished
#else
#include "umi26_m12_check.h"
#endif

static unsigned m12_watch(efi_boot_services *bs, int *release)
{
    const uint64_t start = READ_SYSREG(CNTVCT_EL0);
#ifdef M12_ROUNDS
    uint64_t progress = start, last_pet = start;
    for (unsigned i = 0; i < 100000; ++i) {
        uint64_t now = READ_SYSREG(CNTVCT_EL0);
        if (sched_expired(start, progress, now)) break;
        if (now - last_pet >= SCHED_RATE / 2) {
            m12_pet();
            last_pet = now;
        }
        bs->stall(5000);
#else
    for (unsigned i = 0; i < 10000 && READ_SYSREG(CNTVCT_EL0) - start < 192000000; ++i) {
        m12_pet();
        bs->stall(1000);
#endif
        uint64_t beat = m12_read64(M12_LIVE + 8);
        if (!m12_progress_ok(m12_stage, beat)) return 15;
#ifdef M12_ROUNDS
        if (beat > m12_stage) progress = READ_SYSREG(CNTVCT_EL0);
#endif
        m12_stage = (unsigned)beat;
        if (!beat) continue;
        int state = m12_state();
#ifdef UMI26_M15
        if (state == 0 && beat == 5) m15_poll();
#endif
#ifdef M12_ROUNDS
        if (!state && beat == 6) {
            unsigned prev = sched_count;
            sched_poll(start);
            if (sched_count != prev) progress = READ_SYSREG(CNTVCT_EL0);
        }
#endif
        if (state == 0 || state == 2) continue;
        if (state != 1) return 17;
        bs->stall(1000);
        if (m12_state() != 1) return 17;
        /* A last stage can be published between sampling and CPU_OFF.
         * Take the authoritative snapshot only after observing shutdown. */
        beat = m12_read64(M12_LIVE + 8);
        if (!m12_progress_ok(m12_stage, beat)) return 15;
        m12_stage = (unsigned)beat;
        if (!m12_finished(beat, m12_read64(M12_LIVE), m12_read32(M12_LIVE + 128),
                          m12_read64(M12_OFF), m12_read64(M12_TTEP), M12_BOOT,
                          m12_read32(M12_IRQ), m12_read64(M12_COUNT))) return 15;
        *release = 1;
#if defined(UMI26_M13) || defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
        uint64_t sample[8];
        m8_sync(M12_SAMPLE, 128, 0);
        for (unsigned j = 0; j < 8; ++j)
            sample[j] = ((volatile uint64_t *)M12_SAMPLE)[j];
#ifdef M12_ROUNDS
        return sched_verify(start, sample);
#elif defined(UMI26_M16)
        return m16_decode(sample, m12_stage, m12_read64(M12_COUNT), &m16_count);
#elif defined(UMI26_M15)
        return m15_verify(sample);
#elif defined(UMI26_M14)
        uint64_t count = m12_read64(M12_COUNT);
        m14_count = count < 2 ? (unsigned)count : 2;
        return m14_decode(sample, m12_stage, count);
#else
        if (!m13_decode(sample, M12_CORE, &m13_flags)) return 21;
#endif
#endif
        return M7_OK;
    }
#ifdef M12_ROUNDS
    sched_monitored = READ_SYSREG(CNTVCT_EL0) - start;
    if (m12_stage == 6 && sched_count < SCHED_TOTAL) return sched_bad ? 27 : 28;
    return m12_stage >= 4 ? 16 : 14;
#elif defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16)
    return m12_stage >= 4 ? 16 : 14;
#else
    return m12_stage == 4 ? 16 : 14;
#endif
}

static unsigned m12_run(efi_boot_services *bs, int *release)
{
    if ((uintptr_t)m12_end - (uintptr_t)m12_blob != M12_SIZE) return 19;
    uint64_t src = (uintptr_t)m12_blob;
    if (src > ~(uint64_t)0 - M12_SIZE ||
        (src < M12_LIMIT + UMI26_LOG_BYTES && src + M12_SIZE > UMI26_TRIAL_BASE)) return 19;
    for (uint64_t p = M12_LOAD; p < M12_TOP; p += 4096)
        if (!m8_identity(p, 1)) return 12;
    volatile uint64_t *to = (volatile uint64_t *)M12_LOAD;
    const uint64_t *from = (const uint64_t *)m12_blob;
    for (unsigned i = 0; i < M12_SIZE / 8; ++i) to[i] = from[i];
    m12_pet();
    m8_sync(M12_LOAD, M12_SIZE, 0);
    for (unsigned i = 0; i < M12_SIZE / 8; ++i)
        if (to[i] != from[i]) return 18;
    if (m12_read64(M12_LIVE) != 0x214556494c554e58ULL || m12_read64(M12_LIVE + 8) ||
        m12_read32(M12_LIVE + 128) || m12_read64(M12_OFF) ||
        m12_read32(M12_IRQ) || m12_read64(M12_COUNT) ||
        m12_read64(M12_ARGS + 16) != UMI26_TRIAL_BASE ||
        m12_read64(M12_ARGS + 24) != UMI26_TRIAL_SIZE - UMI26_LOG_BYTES ||
        m12_read64(M12_ARGS + 32) != M12_TOP ||
        !umi26_layout_ok(UMI26_TRIAL_BASE, UMI26_TRIAL_SIZE - UMI26_LOG_BYTES,
                         M12_TOP, m12_read64(M12_ARGS + 8), m12_read64(M12_ARGS + 96),
                         m12_read32(M12_ARGS + 104))) return 19;
#if defined(UMI26_M13) || defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
    if (m12_read64(M12_SAMPLE)) return 19;
#endif
#ifdef M12_ROUNDS
    for (unsigned j = 0; j < SCHED_TOTAL * 8; ++j)
        if (((volatile uint64_t *)M12_ROUNDS)[j]) return 19;
#endif
#if defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
    /* Reject video and stale worker state before releasing CPU 7. */
    for (unsigned j = 40; j < 88; j += 8)
        if (m12_read64(M12_ARGS + j)) return 19;
    for (unsigned j = 8; j < 64; j += 8)
        if (m12_read64(M12_SAMPLE + j)) return 19;
#endif
#ifdef UMI26_M15
    for (unsigned j = 0; j < 768 / 8; ++j)
        if (((volatile uint64_t *)M12_PULSES)[j]) return 19;
#endif
    uint8_t *seed = (uint8_t *)M12_SEED;
    for (unsigned i = 0; i < 256; ++i) if (seed[i]) return 19;
    if (EFI_ERROR(umi26_seed(bs, seed))) return 20;
    m8_sync(M12_TREE, UMI26_DT_BYTES, 0);
    m12_pet();
    if (m12_state() != 1) return 11;
    if ((int32_t)psci_call(0xc4000003, M12_CORE, (uintptr_t)m12_entry, 0)) return 13;
    *release = 0;
    return m12_watch(bs, release);
}

static unsigned m12_test(efi_boot_services *bs)
{
    if (!bs || !bs->get_memory_map || !bs->allocate_pages || !bs->free_pages ||
        !bs->stall || !m12_ready()) return 10;
    int state = m12_state();
    if (state != 1) return state == 0 || state == 2 ? 11 : 17;
    unsigned status = umi26_memory_owner(bs, EfiConventionalMemory);
    if (status) return status;
    uint64_t p = UMI26_TRIAL_BASE;
    if (bs->allocate_pages(AllocateAddress, 1, UMI26_TRIAL_PAGES, &p)) return M7_ALLOC;
    if (p != UMI26_TRIAL_BASE) return M7_ADDRESS;
    if (umi26_memory_owner(bs, 1)) status = M7_OWNER;
    else {
        int release = 1;
        status = m12_run(bs, &release);
        if (!release) return status; /* Quarantine the whole window until reset. */
        if (status != 12 && status != 19) {
            umi_rng_wipe((void *)M12_LOAD, M12_SIZE);
            m8_sync(M12_LOAD, M12_SIZE, 0);
            m12_pet();
        }
    }
    if (bs->free_pages(p, UMI26_TRIAL_PAGES)) return M7_FREE;
    if (umi26_memory_owner(bs, EfiConventionalMemory)) return M7_RESTORE;
    return status;
}
static void umi26_m12_once(efi_boot_services *bs)
{
    if (umi26_memory_result == M7_NOT_RUN) umi26_memory_result = m12_test(bs);
}
#endif
