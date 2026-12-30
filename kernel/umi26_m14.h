/* One (M14) or five acknowledged (M15) virtual timer interrupts on CPU 7, before the scheduler starts.
 * No writes to the shared distributor. Only QEMU owns its GICR sleep state. */
#if defined(UMI26_QEMU_VIRT) || defined(UMI26_M12) || defined(UMI26_M13) || UMI26_BOOT_CPU != 7
#error "M14 requires the dedicated CPU 7 profile"
#endif
#if defined(UMI26_M15) && defined(UMI26_M14)
#error "Choose one CPU 7 timer profile"
#endif
#ifdef UMI26_M15
#define TIMER_SYMBOL(name) umi26_m15_##name
#define TIMER_PREFIX "_umi26_m15_"
#define TIMER_MAGIC 0x2149523531494d55ULL
#else
#define TIMER_SYMBOL(name) umi26_m14_##name
#define TIMER_PREFIX "_umi26_m14_"
#define TIMER_MAGIC 0x2149523431494d55ULL
#endif
#include "umi26_m14_gic.h"
extern int TIMER_SYMBOL(ready)(void);
extern uint64_t cpu_ttep;
volatile uint64_t TIMER_SYMBOL(state) __attribute__((aligned(128)));
volatile uint64_t TIMER_SYMBOL(sample)[8] __attribute__((aligned(128)));
static uint8_t m14_stack[32768] __attribute__((aligned(16384)));
static volatile uint64_t m14_start, m14_vector, m14_ctl, m14_latency, m14_calls;
#define M14_TICKS 192000ULL
#define M14_LIMIT 19200000ULL
#define M14_R(r) __builtin_arm_rsr64(#r)
#define M14_W(r, v) __builtin_arm_wsr64(#r, (v))

static void m14_flush(const volatile void *address)
{
    __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(address) : "memory");
}

#ifdef UMI26_M15
#include "umi26_m15.h"
#define TIMER_EXPECTED m15_expected
#else
#define TIMER_EXPECTED 1u
#endif

/* Close the CPU priority gate before exception return, even for an
 * unexpected interrupt. Count only a completed XNU timer callback and EOI. */
static void
TIMER_SYMBOL(irq)(void *target, void *ref, void *nub, int source)
{
    (void)target; (void)ref; (void)nub; (void)source;
    uint64_t ack = M14_R(ICC_IAR1_EL1);
    uint32_t id = ack & 0xffffff;
    M14_W(ICC_PMR_EL1, 0);
    irq_sync();
    m14_vector = id;
    m14_ctl = M14_R(CNTV_CTL_EL0);
    m14_latency = irq_ticks() - m14_start;
    ++m14_calls;
    M14_W(CNTV_CTL_EL0, 2);
    irq_sync();
    if (id >= 1020 && id <= 1023) return;
    bool valid = id == UMI26_VTIMER && m14_calls == TIMER_EXPECTED && m14_ctl == 5 &&
                 m14_latency >= M14_TICKS && m14_latency < M14_LIMIT &&
                 getCpuDatap()->cpu_int_state != NULL;
    if (valid) {
        getCpuDatap()->cpu_decrementer = -1;
        rtclock_intr(TRUE);
    }
    M14_W(CNTV_CTL_EL0, 2);
    irq_sync();
    M14_W(ICC_EOIR1_EL1, ack);
    if (split_eoi) {
        __asm__ volatile("isb" ::: "memory");
        M14_W(ICC_DIR_EL1, ack);
    }
    irq_sync();
    if (valid) ++umi26_irq_count;
}

static unsigned
m14_run(void)
{
    uint64_t gic = (M14_R(ID_AA64PFR0_EL1) >> 24) & 15;
    if ((gic != 1 && gic != 3) || !(M14_R(ICC_SRE_EL1) & 1) ||
        (M14_R(CNTV_CTL_EL0) & 1)) return 22;
    uintptr_t dist = ml_io_map_with_prot(UMI26_GIC_DIST, UMI26_PAGE_BYTES, VM_PROT_READ);
    uintptr_t rd = ml_io_map(UMI26_GIC_RD, UMI26_RD_BYTES);
    uintptr_t frame;
    irq_sync();
    if (!dist || !rd || (irq_read32(dist) & 0x80000012) != UMI26_GICD_READY ||
        !umi26_find_frame(rd, UMI26_AFFINITY, &frame)) return 22;
    cpu_data_t *cdp = getCpuDatap();
    processor_t cpu = current_processor();
    thread_t boot = current_thread();
    if (!cdp || !boot || !cpu || cpu->active_thread || cdp->interrupt_handler ||
        cdp->cpu_int_state || M14_R(ICC_IGRPEN1_EL1)) return 22;
#ifdef UMI26_QEMU_PAIRED
    if (M14_R(ICC_IGRPEN0_EL1)) return 22;
#endif
#ifndef UMI26_M15
#ifdef UMI26_QEMU_PAIRED
    /* Test harness can withhold delivery, never synthesize an interrupt. */
    bool masked = TIMER_SYMBOL(sample)[7] == 1;
#else
    const bool masked = false;
#endif
#endif
    uint64_t old_pmr = M14_R(ICC_PMR_EL1), old_ctl = M14_R(CNTV_CTL_EL0) & 3;
    uint64_t old_deadline = M14_R(CNTV_CVAL_EL0);
    split_eoi = (M14_R(ICC_CTLR_EL1) & 2) != 0;
    struct m14_bank bank = {0};
    if (!m14_prepare(&bank, frame)) return m14_restore(&bank) ? 22 : 24;
    unsigned status = 22;
    void *sp = cdp->istackptr;
    vm_offset_t top = cdp->intstack_top;
    uint64_t before = cdp->cpu_stat.timer_cnt;
    cdp->istackptr = m14_stack + sizeof(m14_stack);
    cdp->intstack_top = (vm_offset_t)cdp->istackptr;
    cpu->active_thread = boot;
    ml_install_interrupt_handler(NULL, 0, NULL, TIMER_SYMBOL(irq), NULL);
    M14_W(ICC_PMR_EL1, 0xb0);
    M14_W(ICC_IGRPEN1_EL1, 1);
    irq_sync();
    if ((M14_R(ICC_IGRPEN1_EL1) & 1) && M14_R(ICC_PMR_EL1) > 0xa0 &&
        (M14_R(ICC_HPPIR1_EL1) & 0xffffff) == 1023) {
        umi26_irq_stage = 5;
        umi26_progress(5);
#ifdef UMI26_M15
        status = m15_series(cdp, frame, before);
#else
        m14_start = irq_ticks();
        M14_W(CNTV_CVAL_EL0, m14_start + M14_TICKS);
        M14_W(CNTV_CTL_EL0, masked ? 3 : 1);
        __asm__ volatile("isb\n\tmsr DAIFClr, #2\n\tisb" ::: "memory");
        for (unsigned i = 0; i < 50000000 && !m14_calls; ++i) {
            if (irq_ticks() - m14_start >= M14_LIMIT) break;
        }
        __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
        status = m14_calls == 1 && umi26_irq_count == 1 &&
                 cdp->cpu_stat.timer_cnt == before + 1 ? 0 : 23;
#endif
    }
    M14_W(CNTV_CTL_EL0, 2);
    M14_W(ICC_IGRPEN1_EL1, 0);
    irq_sync();
    TIMER_SYMBOL(sample)[5] = cdp->cpu_stat.timer_cnt - before;
    ml_install_interrupt_handler(NULL, 0, NULL, NULL, NULL);
    cpu->active_thread = NULL;
    cdp->istackptr = sp;
    cdp->intstack_top = top;
    bool closed = M14_R(ICC_IGRPEN1_EL1) == 0 && !(M14_R(CNTV_CTL_EL0) & 1);
#ifdef UMI26_QEMU_PAIRED
    closed = closed && !M14_R(ICC_IGRPEN0_EL1);
#endif
    bool restored = closed && m14_restore(&bank);
    M14_W(CNTV_CVAL_EL0, old_deadline);
    M14_W(CNTV_CTL_EL0, old_ctl);
    M14_W(ICC_PMR_EL1, old_pmr);
    irq_sync();
    if (!restored || M14_R(ICC_PMR_EL1) != old_pmr ||
        M14_R(CNTV_CVAL_EL0) != old_deadline || (M14_R(CNTV_CTL_EL0) & 3) != old_ctl ||
        !(M14_R(DAIF) & 128)) return 24;
    return status;
}

#ifdef UMI26_QEMU_PAIRED
#define M14_CALL ".globl " TIMER_PREFIX "hvc\n" TIMER_PREFIX "hvc:\n\thvc #0"
#else
#define M14_CALL ".globl " TIMER_PREFIX "smc\n" TIMER_PREFIX "smc:\n\tsmc #0"
#endif
__attribute__((noinline, noreturn)) void
TIMER_SYMBOL(off)(void)
{
    if ((M14_R(MPIDR_EL1) & 0xff00ffffffULL) != UMI26_AFFINITY ||
        M14_R(CurrentEL) != 4 || M14_R(CNTFRQ_EL0) != 19200000 ||
        !(M14_R(DAIF) & 128) || umi26_irq_stage || umi26_irq_count ||
        TIMER_SYMBOL(state) || TIMER_SYMBOL(sample)[0] || !TIMER_SYMBOL(ready)())
        for (;;) __asm__ volatile("wfe");
    unsigned status = m14_run();
    __asm__ volatile("msr DAIFSet, #15\n\tisb" ::: "memory");
    volatile uint64_t *r = TIMER_SYMBOL(sample);
    r[1] = status;
    r[2] = m14_vector;
    r[3] = m14_ctl;
    r[4] = m14_latency;
    r[6] = status != 24;
    r[7] = m14_calls;
    for (unsigned i = 0; i < 8; i += 2) m14_flush(r + i);
    r[0] = TIMER_MAGIC;
    m14_flush(r);
    m14_flush(&cpu_ttep);
    m14_flush(&umi26_irq_count);
    m14_flush(&umi26_irq_stage);
    TIMER_SYMBOL(state) = 7;
    m14_flush(&TIMER_SYMBOL(state));
    __asm__ volatile("mov x0, #2\n\tmovk x0, #0x8400, lsl #16\n\t"
                     "mov x1, xzr\n\tmov x2, xzr\n\tmov x3, xzr\n\t" M14_CALL
                     ::: "x0", "x1", "x2", "x3", "memory");
    TIMER_SYMBOL(state) = 0;
    m14_flush(&TIMER_SYMBOL(state));
    for (;;) __asm__ volatile("wfe");
}

void pe_init_fiq(void)
{
    TIMER_SYMBOL(off)();
}
