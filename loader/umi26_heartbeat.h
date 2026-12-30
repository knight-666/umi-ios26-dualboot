/* M9: closed ARM64 program and a separate, non-code mailbox.
 * The menu has no facility to upload code, set addresses or read RAM. */
#ifndef UMI26_HEARTBEAT_H
#define UMI26_HEARTBEAT_H
#include "umi26_memory.h"
#define M9_CODE 0x103000000ULL
#define M9_DATA 0x140000000ULL
#define M9_SIZE UMI26_PAGE_BYTES
#ifdef UMI26_HANDOFF
#define M9_DATA_BYTES 0x54000ULL
#define M9_REGION_BYTES(i) ((i) ? M9_DATA_BYTES : M9_SIZE)
#define M9_PROGRAM_LIMIT 6144
#elif defined(UMI26_MMU_TEST)
#define M9_DATA_BYTES (4 * M9_SIZE)
#define M9_REGION_BYTES(i) ((i) ? M9_DATA_BYTES : M9_SIZE)
#define M9_PROGRAM_LIMIT 4096
#else
#define M9_DATA_BYTES M9_SIZE
#define M9_REGION_BYTES(i) M9_SIZE
#define M9_PROGRAM_LIMIT 1024
#endif
#define M9_BEATS 5
enum { M9_LOADER_CODE = 1, M9_ENV = 10, M9_BUSY, M9_MAPPING, M9_REFUSED,
       M9_TIMEOUT, M9_INVALID, M9_OFF, M9_QUERY, M9_COPY };
struct m9_box {
    uint64_t token, ack, pad[14];
    uint64_t beat, pc, affinity, el, echo, ticks, done, spare[9];
};
_Static_assert(sizeof(struct m9_box) == 256 &&
               __builtin_offsetof(struct m9_box, beat) == 128 &&
               __builtin_offsetof(struct m9_box, done) == 176, "M9 mailbox ABI");
_Static_assert(M9_SIZE == 16384 && M9_CODE == UMI26_TRIAL_BASE + 0x3000000 &&
               M9_DATA == UMI26_TRIAL_BASE + 0x40000000 &&
               M9_DATA + M9_SIZE <= UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE - UMI26_LOG_BYTES,
               "must match the fixed assembly addresses");
static unsigned umi26_memory_result = M7_NOT_RUN, m9_beats;
#ifdef UMI26_M9_VIRT
#define M9_TARGET 7ULL
#else
#define M9_TARGET 0x700ULL
#endif

#ifndef UMI26_M9_MODEL
#include "umi26_cache.h"
#include "umi26_m9_code.h"
static volatile struct m9_box *m9_data(void) { return (volatile struct m9_box *)M9_DATA; }
static volatile uint8_t *m9_code(void) { return (volatile uint8_t *)M9_CODE; }
static uint64_t m9_length(void) { return (uintptr_t)m9_program_end - (uintptr_t)m9_program; }
static int m9_platform(void)
{
#ifndef UMI26_M9_VIRT
    if (PLAT != &platform_umi || PLAT->psci_hvc || PLAT->core_shift != 8 ||
        PLAT->cores != 8 || READ_SYSREG(CNTFRQ_EL0) != 19200000) return 0;
#endif
#ifdef UMI26_MMU_TEST
    uint64_t mmfr = READ_SYSREG(ID_AA64MMFR0_EL1);
    unsigned granule = (mmfr >> 20) & 15;
    if ((granule != 1 && granule != 2) || !(mmfr & 15)) return 0;
#endif
    uint64_t start = (uintptr_t)m9_entry, end = (uintptr_t)m9_stub_end;
    if ((READ_SYSREG(MPIDR_EL1) & 0xff00ffffffULL) || READ_SYSREG(CurrentEL) != 4 ||
        READ_SYSREG(CNTFRQ_EL0) < 1000 || m8_line() < 16 || m8_line() > 128 ||
        !m9_length() || m9_length() > M9_PROGRAM_LIMIT || (m9_length() & 3) ||
        (start & 2047) || end - start != 4096 ||
        !m8_identity(start, 0) || !m8_identity(end - 1, 0)) return 0;
    m8_sync(start, end - start, 0);
    return 1;
}
static int m9_state(void) { return (int32_t)psci_call(0xc4000004, M9_TARGET, 0, 0); }
static int m9_start(uint64_t token)
{
    return (int32_t)psci_call(0xc4000003, M9_TARGET, (uintptr_t)m9_entry, token);
}
static void m9_pause(efi_boot_services *bs)
{
#ifndef UMI26_M9_VIRT
    wdt_pet();
#endif
    bs->stall(1000);
}
#endif

#ifdef UMI26_HANDOFF
#include "umi26_m11_tables.h"
#else
#ifdef UMI26_MMU_TEST
#include "umi26_m10_tables.h"
#endif
#endif

/* When both CPUs have D-cache enabled clean before invalidating.
 * Never lose CPU 7's newly written evidence by discarding a dirty line. */
#ifdef UMI26_HANDOFF
#define M9_RECEIVE_MODE 0
#else
#define M9_RECEIVE_MODE 1
#endif

static void m9_clean(void)
{
    volatile uint8_t *code = m9_code(), *box = (volatile uint8_t *)m9_data();
    for (unsigned i = 0; i < m9_length(); ++i) code[i] = 0;
    for (unsigned i = 0; i < sizeof(struct m9_box); ++i) box[i] = 0;
    m8_sync((uintptr_t)code, m9_length(), 0);
    m8_sync((uintptr_t)box, sizeof(struct m9_box), 0);
}

static unsigned m9_execute(efi_boot_services *bs, int *release)
{
#ifdef UMI26_MMU_TEST
    for (unsigned off = 0; off < M9_DATA_BYTES; off += 4096)
        if (!m8_identity(M9_DATA + off, 1)) return M9_MAPPING;
#ifdef UMI26_HANDOFF
    if (m9_length() != M9_PROGRAM_LIMIT) return M9_ENV;
    for (unsigned off = 0; off < M9_SIZE; off += 4096)
        if (!m8_identity(M9_CODE + off, 1)) return M9_MAPPING;
#else
    if (!m8_identity(M9_CODE, 1)) return M9_MAPPING;
#endif
#else
    if (!m8_identity(M9_CODE, 1) || !m8_identity(M9_DATA, 1)) return M9_MAPPING;
#endif
    volatile struct m9_box *box = m9_data();
    volatile uint8_t *code = m9_code();
    m9_clean();
    unsigned status = M9_COPY;
#ifdef UMI26_HANDOFF
    if (!m11_install(1)) goto cleanup;
#elif defined(UMI26_MMU_TEST)
    if (!m10_write_tables(1)) goto cleanup;
#endif
    for (unsigned i = 0; i < m9_length(); ++i) code[i] = m9_program[i];
    m8_sync((uintptr_t)code, m9_length(), 0);
    for (unsigned i = 0; i < m9_length(); ++i)
        if (code[i] != m9_program[i]) goto cleanup;
    uint64_t start = READ_SYSREG(CNTVCT_EL0), last = start;
    uint64_t token = (start & 0x3fffffffULL) | 0x40000000ULL;
    uint64_t hz = READ_SYSREG(CNTFRQ_EL0);
#ifdef UMI26_HANDOFF
    if (!m11_inputs(token)) goto cleanup;
#endif
    box->token = token;
    m8_sync((uintptr_t)box, 128, 0);
    if (box->token != token || box->ack || box->beat || box->done) goto cleanup;
    if (m9_start(token)) { status = M9_REFUSED; goto cleanup; }
    *release = 0;
    for (unsigned n = 0; n < 3000 && READ_SYSREG(CNTVCT_EL0) - start < 3 * hz; ++n) {
        m9_pause(bs);
        m8_sync((uintptr_t)box + 128, 128, M9_RECEIVE_MODE);
#ifdef UMI26_MMU_TEST
        if (box->spare[7]) return M9_INVALID;
#endif
        uint64_t beat = box->beat;
        if (beat != m9_beats) {
            if (beat != m9_beats + 1 || beat > M9_BEATS) return M9_INVALID;
            m8_sync((uintptr_t)box + 128, 128, M9_RECEIVE_MODE);
            uint64_t stamp = box->ticks;
#ifdef UMI26_HANDOFF
            if (!m11_translated(box)) return M9_INVALID;
#elif defined(UMI26_MMU_TEST)
            if (!m10_translated(box)) return M9_INVALID;
#endif
            if (box->beat != beat ||
#ifndef UMI26_MMU_TEST
                box->pc != M9_CODE ||
#endif
                box->echo != token ||
                (box->affinity & 0xff00ffffffULL) != M9_TARGET || box->el != 4 ||
                box->done || stamp < last || stamp - last < hz / 10 ||
                stamp > READ_SYSREG(CNTVCT_EL0)) return M9_INVALID;
            last = stamp;
            m9_beats++;
            box->ack = beat;
            m8_sync((uintptr_t)box, 128, 0);
            continue;
        }
        if (!box->done) continue;
        if (m9_beats != M9_BEATS || box->done != token) return M9_INVALID;
#ifdef UMI26_MMU_TEST
        m8_sync((uintptr_t)box + 128, 128, M9_RECEIVE_MODE);
#ifdef UMI26_HANDOFF
        if (!m11_returned(box) || box->spare[7]) return M9_INVALID;
#else
        if (!m10_returned(box) || box->spare[7]) return M9_INVALID;
#endif
#endif
        int state = m9_state();
        if (state == 1) {
            m9_pause(bs);
            if (m9_state() != 1) return M9_QUERY;
            *release = 1;
#ifdef UMI26_HANDOFF
            m8_sync((uintptr_t)m11_input(), M11_INPUT_LEN, 0);
            if (!m11_check(m11_input(), token)) { status = M9_INVALID; goto cleanup; }
#endif
            status = M7_OK;
            goto cleanup;
        }
        if (state != 0 && state != 2) return M9_QUERY;
    }
    return m9_beats == M9_BEATS ? M9_OFF : M9_TIMEOUT;
cleanup:
#ifdef UMI26_HANDOFF
    if (!m11_clear()) return M9_COPY;
#elif defined(UMI26_MMU_TEST)
    if (!m10_write_tables(0)) return M9_COPY;
#endif
    m9_clean();
    return status;
}

/* Claim only the two regions we use. Keep the rest of the original
 * 2 GiB window available to UEFI. Never retry at another address. */
static unsigned m9_test(efi_boot_services *bs)
{
    if (!bs || !bs->stall || !bs->allocate_pages || !bs->free_pages ||
        !bs->get_memory_map || !m9_platform()) return M9_ENV;
    int state = m9_state();
    if (state != 1) return state == 0 || state == 2 ? M9_BUSY : M9_QUERY;
    unsigned status = umi26_memory_owner(bs, EfiConventionalMemory);
    if (status) return status;
    const uint64_t bases[2] = {M9_CODE, M9_DATA};
    const unsigned types[2] = {M9_LOADER_CODE, EfiLoaderData};
    unsigned count = 0;
    for (; count < 2; ++count) {
        uint64_t p = bases[count];
        if (bs->allocate_pages(AllocateAddress, types[count], M9_REGION_BYTES(count) >> 12, &p)) {
            status = M7_ALLOC;
            break;
        }
        if (p != bases[count]) { status = M7_ADDRESS; break; }
    }
    if (count == 2) {
        if (umi26_region_owner(bs, M9_LOADER_CODE, M9_CODE, M9_SIZE) ||
            umi26_region_owner(bs, EfiLoaderData, M9_DATA, M9_DATA_BYTES)) status = M7_OWNER;
        else {
            int release = 1;
            status = m9_execute(bs, &release);
            if (!release) return status;
        }
    }
    while (count) {
        uint64_t p = bases[--count];
        if (bs->free_pages(p, M9_REGION_BYTES(count) >> 12)) status = M7_FREE;
        else if (umi26_region_owner(bs, EfiConventionalMemory, p, M9_REGION_BYTES(count)) && status != M7_FREE)
            status = M7_RESTORE;
    }
    return status;
}

static void umi26_heartbeat_once(efi_boot_services *bs)
{
    if (umi26_memory_result == M7_NOT_RUN) umi26_memory_result = m9_test(bs);
}
#endif
