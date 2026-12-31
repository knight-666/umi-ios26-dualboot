/* Scheduler diagnostic, one logical CPU, no disk. Stop after the worker
 * returns, before normal user-space and trust-cache initialization. */
#if defined(UMI26_QEMU_VIRT) || defined(UMI26_M12) || defined(UMI26_M13) || \
    defined(UMI26_M14) || defined(UMI26_M15) || UMI26_BOOT_CPU != 7
#error "Scheduler trials require a dedicated core 7 image"
#endif
#include <kern/clock.h>
#include <kern/sched_prim.h>
#include <kern/thread_call.h>
#include "umi26_m14_gic.h"
#if (defined(UMI26_M16) + defined(UMI26_M17) + defined(UMI26_M18)) != 1
#error "Select one scheduler profile"
#endif
#ifdef UMI26_M18
#define SCHED_SYMBOL(name) umi26_m18_##name
#define SCHED_MAGIC 0x2143533831494d55ULL
#define SCHED_PREFIX "_umi26_m18_"
#elif defined(UMI26_M17)
#define SCHED_SYMBOL(name) umi26_m17_##name
#define SCHED_MAGIC 0x2143533731494d55ULL
#define SCHED_PREFIX "_umi26_m17_"
#else
#define SCHED_SYMBOL(name) umi26_m16_##name
#define SCHED_MAGIC 0x2143533631494d55ULL
#define SCHED_PREFIX "_umi26_m16_"
#endif
extern int SCHED_SYMBOL(ready)(void);
extern uint64_t cpu_ttep;
volatile uint64_t SCHED_SYMBOL(state) __attribute__((aligned(128)));
volatile uint64_t SCHED_SYMBOL(sample)[8] __attribute__((aligned(128)));

#define M16_R(r) __builtin_arm_rsr64(#r)
#define M16_W(r, v) __builtin_arm_wsr64(#r, (v))
#define M16_DELAY 960000ULL
#define M16_LIMIT 19200000ULL
static struct m14_bank m16_bank;
static uint64_t m16_old_pmr, m16_old_ctl, m16_old_deadline;
static bool m16_saved;
__attribute__((noinline, noreturn)) void SCHED_SYMBOL(off)(unsigned status);
static thread_t m16_boot;
static volatile unsigned m16_flags, m16_entries;
static uint64_t m16_start;
static volatile uint64_t m16_elapsed;
static char m16_event;

static void m16_flush(const volatile void *p)
{
    __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(p) : "memory");
}

/* Let XNU program subsequent deadlines. Unlike the early M14 self-test,
 * there is no manual rearm, borrowed thread or temporary interrupt stack. */
static void
SCHED_SYMBOL(irq)(void *target, void *ref, void *nub, int source)
{
    (void)target; (void)ref; (void)nub; (void)source;
    uint64_t ack = M16_R(ICC_IAR1_EL1);
    uint32_t id = ack & 0xffffff;
    if (id >= 1020 && id <= 1023) return;
    if (id == UMI26_VTIMER) {
        getCpuDatap()->cpu_decrementer = -1;
        rtclock_intr(TRUE);
    } else {
        M16_W(ICC_PMR_EL1, 0);
    }
    irq_sync();
    M16_W(ICC_EOIR1_EL1, ack);
    if (split_eoi) {
        __asm__ volatile("isb" ::: "memory");
        M16_W(ICC_DIR_EL1, ack);
    }
    irq_sync();
    if (id != UMI26_VTIMER) SCHED_SYMBOL(off)(26);
    ++umi26_irq_count;
}

static bool
m16_restore(void)
{
    if (!m16_saved) return true;
    M16_W(ICC_PMR_EL1, 0);
    M16_W(CNTV_CTL_EL0, 2);
    M16_W(ICC_IGRPEN1_EL1, 0);
    irq_sync();
    bool idle = M16_R(ICC_IGRPEN1_EL1) == 0 && !(M16_R(CNTV_CTL_EL0) & 1);
#ifdef UMI26_QEMU_PAIRED
    idle = idle && !M16_R(ICC_IGRPEN0_EL1);
#endif
    bool ok = idle && m14_restore(&m16_bank);
    M16_W(CNTV_CVAL_EL0, m16_old_deadline);
    M16_W(CNTV_CTL_EL0, m16_old_ctl);
    M16_W(ICC_PMR_EL1, m16_old_pmr);
    irq_sync();
    return ok && M16_R(ICC_PMR_EL1) == m16_old_pmr &&
           (M16_R(CNTV_CTL_EL0) & 3) == m16_old_ctl &&
           M16_R(CNTV_CVAL_EL0) == m16_old_deadline;
}

#ifdef UMI26_QEMU_PAIRED
#define M16_CALL ".globl " SCHED_PREFIX "hvc\n" SCHED_PREFIX "hvc:\n\thvc #0"
#else
#define M16_CALL ".globl " SCHED_PREFIX "smc\n" SCHED_PREFIX "smc:\n\tsmc #0"
#endif

__attribute__((noinline, noreturn)) void
SCHED_SYMBOL(off)(unsigned status)
{
    __asm__ volatile("msr DAIFSet, #15\n\tisb" ::: "memory");
    if (!m16_restore()) status = 24;
    volatile uint64_t *r = SCHED_SYMBOL(sample);
    r[1] = status;
    r[2] = m16_flags;
    r[4] = m16_elapsed;
    r[6] = status != 24;
    r[7] = m16_entries;
    for (unsigned i = 0; i < 8; i += 2) m16_flush(r + i);
    r[0] = SCHED_MAGIC;
    m16_flush(r);
    m16_flush(&cpu_ttep);
    m16_flush(&umi26_irq_count);
    m16_flush(&umi26_irq_stage);
    SCHED_SYMBOL(state) = 7;
    m16_flush(&SCHED_SYMBOL(state));
    __asm__ volatile("mov x0, #2\n\tmovk x0, #0x8400, lsl #16\n\t"
                     "mov x1, xzr\n\tmov x2, xzr\n\tmov x3, xzr\n\t" M16_CALL
                     ::: "x0", "x1", "x2", "x3", "memory");
    SCHED_SYMBOL(state) = 0;
    m16_flush(&SCHED_SYMBOL(state));
    for (;;) __asm__ volatile("wfe");
}

void
pe_init_fiq(void)
{
    if ((M16_R(MPIDR_EL1) & 0xff00ffffffULL) != UMI26_AFFINITY ||
        M16_R(CurrentEL) != 4 || M16_R(CNTFRQ_EL0) != 19200000 ||
        !(M16_R(DAIF) & 128) || umi26_irq_stage || umi26_irq_count ||
        SCHED_SYMBOL(state) || SCHED_SYMBOL(sample)[0] || !SCHED_SYMBOL(ready)())
        for (;;) __asm__ volatile("wfe");
    uint64_t gic = (M16_R(ID_AA64PFR0_EL1) >> 24) & 15;
    if ((gic != 1 && gic != 3) || !(M16_R(ICC_SRE_EL1) & 1) ||
        (M16_R(CNTV_CTL_EL0) & 1) || M16_R(ICC_IGRPEN1_EL1) ||
        getCpuDatap()->interrupt_handler) SCHED_SYMBOL(off)(22);
#ifdef UMI26_QEMU_PAIRED
    if (M16_R(ICC_IGRPEN0_EL1)) SCHED_SYMBOL(off)(22);
#endif
    uintptr_t dist = ml_io_map_with_prot(UMI26_GIC_DIST, UMI26_PAGE_BYTES, VM_PROT_READ);
    uintptr_t rd = ml_io_map(UMI26_GIC_RD, UMI26_RD_BYTES), frame;
    irq_sync();
    if (!dist || !rd || (irq_read32(dist) & 0x80000012) != UMI26_GICD_READY ||
        !umi26_find_frame(rd, UMI26_AFFINITY, &frame)) SCHED_SYMBOL(off)(22);
    m16_old_ctl = M16_R(CNTV_CTL_EL0) & 3;
    m16_old_deadline = M16_R(CNTV_CVAL_EL0);
    m16_old_pmr = M16_R(ICC_PMR_EL1);
    m16_saved = true;
    split_eoi = (M16_R(ICC_CTLR_EL1) & 2) != 0;
    if (!m14_prepare(&m16_bank, frame)) SCHED_SYMBOL(off)(22);
    M16_W(CNTV_CTL_EL0, 2);
    ml_install_interrupt_handler(NULL, 0, NULL, SCHED_SYMBOL(irq), NULL);
    M16_W(ICC_PMR_EL1, 0xb0);
    M16_W(ICC_IGRPEN1_EL1, 1);
    irq_sync();
    if (!(M16_R(ICC_IGRPEN1_EL1) & 1) || M16_R(ICC_PMR_EL1) <= 0xa0 ||
        (M16_R(ICC_HPPIR1_EL1) & 0xffffff) != 1023) SCHED_SYMBOL(off)(22);
    umi26_irq_stage = 5;
    umi26_progress(5);
}

void
SCHED_SYMBOL(boot_thread)(thread_t thread)
{
    if (thread && !m16_boot) {
        m16_boot = thread;
        m16_flags = 1;
    }
}

void
SCHED_SYMBOL(scheduled)(void)
{
    /* sched_startup can return before a second thread is dispatched.
     * Verify the actual switch across the blocking wait below. */
    if (m16_flags == 1 && current_thread() == m16_boot &&
        current_processor()->active_thread == m16_boot) m16_flags |= 2;
}

#ifdef UMI26_M18
#include "umi26_m18.h"
#elif defined(UMI26_M17)
#include "umi26_m17.h"
#else
__attribute__((noinline)) void
umi26_m16_worker(thread_call_param_t token, thread_call_param_t unused)
{
    (void)unused;
    ++m16_entries;
    m16_elapsed = irq_ticks() - m16_start;
    thread_t worker = current_thread();
    if (m16_flags != 15 || token != &m16_event || m16_entries != 1 ||
        !worker || worker == m16_boot || current_processor()->active_thread != worker ||
        ml_at_interrupt_context() || !ml_get_interrupts_enabled() ||
        m16_elapsed < M16_DELAY || m16_elapsed >= M16_LIMIT) return;
    m16_flags |= 16;
    if (thread_wakeup((event_t)&m16_event) == KERN_SUCCESS) m16_flags |= 32;
}

__attribute__((noinline, noreturn)) void
umi26_m16_after_spllo(void)
{
    if (m16_flags != 3 || current_thread() != m16_boot || ml_at_interrupt_context() ||
        !ml_get_interrupts_enabled()) SCHED_SYMBOL(off)(26);
    m16_flags |= 4;
    thread_call_t work = thread_call_allocate_with_options(umi26_m16_worker, &m16_event,
        THREAD_CALL_PRIORITY_HIGH, THREAD_CALL_OPTIONS_ONCE);
    if (!work) SCHED_SYMBOL(off)(26);
    /* Read both counters with IRQs masked so one tick cannot split the pair. */
    __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
    uint64_t switches = thread_c_switch(m16_boot);
    uint64_t irq_before = umi26_irq_count;
    uint64_t clocks_before = getCpuDatap()->cpu_stat.timer_cnt;
    __asm__ volatile("msr DAIFClr, #2\n\tisb" ::: "memory");
    m16_start = irq_ticks();
    uint64_t now = mach_absolute_time();
    if (assert_wait_deadline((event_t)&m16_event, THREAD_UNINT, now + M16_LIMIT) != THREAD_WAITING)
        SCHED_SYMBOL(off)(26);
    uint64_t delay = M16_DELAY;
#ifdef UMI26_QEMU_PAIRED
    /* Negative test only: let the wait expire before the work is due. */
    if (SCHED_SYMBOL(sample)[7] == 1) delay = M16_LIMIT * 2;
#endif
    if (!thread_call_enter_delayed(work, now + delay)) m16_flags |= 8;
    wait_result_t result = thread_block(THREAD_CONTINUE_NULL);
    bool canceled = thread_call_cancel_wait(work);
    bool released = thread_call_free(work);
#ifdef UMI26_QEMU_PAIRED
    /* A cancellation failure or a spurious wake is not the timeout we injected. */
    if (delay != M16_DELAY && (result != THREAD_TIMED_OUT || !canceled || !released ||
        m16_entries || irq_ticks() - m16_start < M16_LIMIT ||
        current_thread() != m16_boot || thread_c_switch(m16_boot) <= switches))
        SCHED_SYMBOL(off)(15);
#endif
    if (result == THREAD_AWAKENED && !canceled && released &&
        m16_entries == 1 && current_thread() == m16_boot &&
        current_processor()->active_thread == m16_boot && thread_c_switch(m16_boot) > switches)
        m16_flags |= 64;
    __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
    uint64_t interrupts = umi26_irq_count - irq_before;
    uint64_t clocks = getCpuDatap()->cpu_stat.timer_cnt - clocks_before;
    SCHED_SYMBOL(sample)[3] = interrupts;
    SCHED_SYMBOL(sample)[5] = clocks;
    if (interrupts && interrupts == clocks) m16_flags |= 128;
    SCHED_SYMBOL(off)(m16_flags == 255 ? 0 : 26);
}
#endif
