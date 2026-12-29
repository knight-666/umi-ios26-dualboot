/* M8 only. CPU 0 owns UEFI and the request lines. The stackless peer
 * writes the response lines with translation disabled, then powers off. */
#ifndef UMI26_EXCHANGE_H
#define UMI26_EXCHANGE_H
#include "umi26_memory.h"

struct m8_slot {
    uint64_t request, input[8], spare0[7];
    uint64_t response, output[8], affinity, level, spare1[5];
};
_Static_assert(sizeof(struct m8_slot) == 256 &&
               __builtin_offsetof(struct m8_slot, response) == 128 &&
               __builtin_offsetof(struct m8_slot, affinity) == 200, "M8 mailbox ABI");
#define M8_LAST (UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE - UMI26_LOG_BYTES - UMI26_PAGE_BYTES)
_Static_assert(UMI26_TRIAL_BASE == 0x100000000ULL &&
               UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE / 2 == 0x140000000ULL &&
               M8_LAST == 0x17fefc000ULL, "must match the three fixed peer addresses");
static unsigned umi26_memory_result = M7_NOT_RUN, m8_rounds;
enum { M8_ENV = 10, M8_BUSY, M8_MAPPING, M8_REFUSED, M8_TIMEOUT, M8_INVALID,
       M8_OFF, M8_QUERY, M8_READBACK };
#ifdef UMI26_M8_VIRT
#define M8_TARGET 7ULL
#define M8_POWER "hvc #0\n"
#else
#define M8_TARGET 0x700ULL
#define M8_POWER "smc #0\n"
#endif

#ifndef UMI26_M8_MODEL
extern void umi26_m8_entry(void), umi26_m8_end(void);
__asm__(".text\n"
        ".balign 128\n"
        ".globl umi26_m8_entry\n"
        "umi26_m8_entry:\n"
        "msr daifset, #15\n"
        "mrs x4, CurrentEL\n"
        "cmp x4, #4\n"
        "b.ne 8f\n"
        "mrs x5, sctlr_el1\n"
        "tbnz x5, #0, 8f\n"
        "mrs x6, mpidr_el1\n"
        "ubfx x7, x6, #0, #24\n"
#ifdef UMI26_M8_VIRT
        "cmp x7, #7\n"
#else
        "cmp x7, #0x700\n"
#endif
        "b.ne 8f\n"
        "ubfx x7, x6, #32, #8\n"
        "cbnz x7, 8f\n"
        "cbz x0, 8f\n"
        "mov x9, #0x100000000\n"
        "mov w10, #0\n"
        "1: mov x11, #0x1000000\n"
        "2: ldr x12, [x9]\n"
        "cmp x12, x0\n"
        "b.eq 3f\n"
        "subs x11, x11, #1\n"
        "b.ne 2b\n"
        "b 8f\n"
        "3: dmb sy\n"
        "add x13, x9, #8\n"
        "add x14, x9, #136\n"
        "mov w15, #8\n"
        "4: ldr x16, [x13], #8\n"
        "eon x16, x0, x16\n"
        "str x16, [x14], #8\n"
        "subs w15, w15, #1\n"
        "b.ne 4b\n"
        "str x6, [x9, #200]\n"
        "str x4, [x9, #208]\n"
        "dsb sy\n"
        "str x0, [x9, #128]\n"
        "dsb sy\n"
        "sev\n"
        "add x0, x0, #1\n"
        "add w10, w10, #1\n"
        "cmp w10, #3\n"
        "b.eq 8f\n"
        "movz x9, #1, lsl #32\n"
        "movk x9, #0x4000, lsl #16\n"
        "cmp w10, #1\n"
        "b.eq 1b\n"
        "movk x9, #0x7fef, lsl #16\n"
        "movk x9, #0xc000\n"
        "b 1b\n"
        "8: mov x0, #2\n"
        "movk x0, #0x8400, lsl #16\n"
        "mov x1, xzr\nmov x2, xzr\nmov x3, xzr\n"
        M8_POWER
        "9: wfe\nb 9b\n"
        ".globl umi26_m8_end\numi26_m8_end:\n");

static int m8_identity(uint64_t va, int writable)
{
    uint64_t par, old = READ_SYSREG(PAR_EL1);
    if (writable)
        __asm__ volatile("at s1e1w, %0" :: "r"(va) : "memory");
    else
        __asm__ volatile("at s1e1r, %0" :: "r"(va) : "memory");
    __asm__ volatile("isb" ::: "memory");
    par = READ_SYSREG(PAR_EL1);
    __asm__ volatile("msr par_el1, %0\nisb" :: "r"(old) : "memory");
    return !(par & 1) && (par & 0x0000fffffffff000ULL) == (va & ~4095ULL);
}

static volatile struct m8_slot *m8_at(unsigned i)
{
    const uint64_t p[] = {UMI26_TRIAL_BASE, UMI26_TRIAL_BASE + UMI26_TRIAL_SIZE / 2, M8_LAST};
    return (volatile struct m8_slot *)(uintptr_t)p[i];
}

static unsigned m8_line(void) { return 4u << ((READ_SYSREG(CTR_EL0) >> 16) & 15); }
static void m8_sync(uint64_t start, uint64_t bytes, int invalidate)
{
    unsigned line = m8_line();
    __asm__ volatile("dsb sy" ::: "memory");
    for (uint64_t p = start; p < start + bytes; p += line) {
        if (invalidate)
            __asm__ volatile("dc ivac, %0" :: "r"(p) : "memory");
        else
            __asm__ volatile("dc civac, %0" :: "r"(p) : "memory");
    }
    __asm__ volatile("dsb sy" ::: "memory");
}
static int m8_platform(void)
{
#ifndef UMI26_M8_VIRT
    if (PLAT != &platform_umi || PLAT->psci_hvc || PLAT->core_shift != 8 ||
        PLAT->cores != 8 || READ_SYSREG(CNTFRQ_EL0) != 19200000) return 0;
#endif
    uint64_t pc = (uintptr_t)umi26_m8_entry, end = (uintptr_t)umi26_m8_end;
    if ((READ_SYSREG(MPIDR_EL1) & 0xff00ffffffULL) || READ_SYSREG(CurrentEL) != 4 ||
        m8_line() < 16 || m8_line() > 128 || (pc & 127) || end <= pc || end - pc > 512 ||
        !m8_identity(pc, 0) || !m8_identity(end - 1, 0)) return 0;
    m8_sync(pc, end - pc, 0);
    return 1;
}
static int m8_state(void) { return (int32_t)psci_call(0xc4000004, M8_TARGET, 0, 0); }
static int m8_start(uint64_t cookie)
{
    return (int32_t)psci_call(0xc4000003, M8_TARGET, (uintptr_t)umi26_m8_entry, cookie);
}
static void m8_pause(efi_boot_services *bs)
{
#ifndef UMI26_M8_VIRT
    wdt_pet();
#endif
    bs->stall(500);
}
#endif

static void m8_clear(void)
{
    for (unsigned i = 0; i < 3; ++i) {
        volatile struct m8_slot *s = m8_at(i);
        volatile uint8_t *p = (volatile uint8_t *)s;
        for (unsigned j = 0; j < sizeof(*s); ++j) p[j] = 0;
        m8_sync((uintptr_t)s, sizeof(*s), 0);
    }
}

static uint64_t m8_word(uint64_t cookie, unsigned j)
{
    return (0x55aa55aa33cc33ccULL + 0x0102030405060708ULL * j) ^ (cookie << 29);
}
static int m8_send(unsigned i, uint64_t cookie)
{
    volatile struct m8_slot *s = m8_at(i);
    for (unsigned j = 0; j < 8; ++j) s->input[j] = m8_word(cookie, j);
    m8_sync((uintptr_t)s, 128, 0);
    for (unsigned j = 0; j < 8; ++j)
        if (s->input[j] != m8_word(cookie, j)) return 0;
    s->request = cookie;
    m8_sync((uintptr_t)s, 128, 0);
    return 1;
}
static int m8_receive(unsigned i, uint64_t cookie)
{
    volatile struct m8_slot *s = m8_at(i);
    m8_sync((uintptr_t)s + 128, 128, 1);
    if (!s->response) return 0;
    /* Re-fetch the payload after seeing the publication word. */
    m8_sync((uintptr_t)s + 128, 128, 1);
    if (s->response != cookie || s->level != 4 ||
        (s->affinity & 0xff00ffffffULL) != M8_TARGET) return -1;
    for (unsigned j = 0; j < 8; ++j)
        if (s->output[j] != ~(m8_word(cookie, j) ^ cookie)) return -1;
    return 1;
}

static unsigned m8_run(efi_boot_services *bs, int *release)
{
    for (unsigned i = 0; i < 3; ++i)
        if (!m8_identity((uintptr_t)m8_at(i), 1)) return M8_MAPPING;
    m8_clear();
    uint64_t start = READ_SYSREG(CNTVCT_EL0);
    uint64_t cookie = (start & 0x3fffffffULL) | 0x40000000ULL;
    unsigned status = M8_READBACK;
    if (!m8_send(0, cookie)) goto clear;
    if (m8_start(cookie)) { status = M8_REFUSED; goto clear; }
    /* No proof of quiescence means no reuse until firmware reset. */
    *release = 0;
    for (unsigned n = 0; n < 4000 && READ_SYSREG(CNTVCT_EL0) - start <
             2 * READ_SYSREG(CNTFRQ_EL0); ++n) {
        m8_pause(bs);
        if (m8_rounds < 3) {
            int result = m8_receive(m8_rounds, cookie + m8_rounds);
            if (result < 0) return M8_INVALID;
            if (!result) continue;
            ++m8_rounds;
            if (m8_rounds < 3) {
                if (!m8_send(m8_rounds, cookie + m8_rounds)) return M8_READBACK;
                continue;
            }
        }
        int state = m8_state();
        if (state == 1) {
            m8_pause(bs);
            if (m8_state() != 1) return M8_QUERY;
            *release = 1;
            status = M7_OK;
            goto clear;
        }
        if (state != 0 && state != 2) return M8_QUERY;
    }
    return m8_rounds == 3 ? M8_OFF : M8_TIMEOUT;
clear:
    m8_clear();
    return status;
}

static unsigned m8_test(efi_boot_services *bs)
{
    if (!bs || !bs->stall || !bs->allocate_pages || !bs->free_pages || !bs->get_memory_map ||
        !m8_platform() || !umi26_window_ok(UMI26_TRIAL_BASE, UMI26_TRIAL_SIZE,
                                         UMI26_TRIAL_BASE + 0x4000000)) return M8_ENV;
    int state = m8_state();
    if (state != 1) return state == 0 || state == 2 ? M8_BUSY : M8_QUERY;
    unsigned status = umi26_memory_owner(bs, EfiConventionalMemory);
    if (status) return status;
    uint64_t address = UMI26_TRIAL_BASE;
    if (bs->allocate_pages(AllocateAddress, EfiLoaderData, UMI26_TRIAL_PAGES, &address))
        return M7_ALLOC;
    if (address != UMI26_TRIAL_BASE) return M7_ADDRESS;
    int release = 1;
    status = umi26_memory_owner(bs, EfiLoaderData) == M7_OK ? m8_run(bs, &release) : M7_OWNER;
    if (!release) return status;
    if (bs->free_pages(address, UMI26_TRIAL_PAGES)) return M7_FREE;
    if (umi26_memory_owner(bs, EfiConventionalMemory) != M7_OK) return M7_RESTORE;
    return status;
}

static void umi26_exchange_once(efi_boot_services *bs)
{
    if (umi26_memory_result == M7_NOT_RUN) umi26_memory_result = m8_test(bs);
}
#endif
