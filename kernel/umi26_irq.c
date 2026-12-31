/* UMI single-CPU RAM diagnostic. No device or interprocessor IRQ support. */
#undef PEXPERT_KERNEL_PRIVATE
#include <arm/cpu_internal.h>
#include <arm/machine_routines.h>
#include <arm/rtclock.h>
#if defined(UMI26_QEMU_VIRT) || defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
#include <kern/processor.h>
#include <kern/thread.h>
#endif
#include <pexpert/arm64/board_config.h>
#include "board.h"
#include "umi26_layout.h"

#if !defined(ARM64_BOARD_CONFIG_UMI) || !HAS_GIC_V3 || !ARM_ARCH_TIMER || USE_APPLEARMSMP
#error "Expected generic UMI IRQ dispatch"
#endif

static uint32_t irq_read32(uintptr_t a) { return *(volatile uint32_t *)a; }
static uint64_t irq_read64(uintptr_t a) { return *(volatile uint64_t *)a; }
volatile uint64_t umi26_irq_count;
volatile uint32_t umi26_irq_stage;

#ifdef UMI26_M13
#if defined(UMI26_QEMU_VIRT) || defined(UMI26_M12) || UMI26_BOOT_CPU != 7
#error "Only the dedicated core 7 M13 profile can sample the GIC"
#endif
static uint64_t m13_sre(void)
{
    uint64_t gic = (__builtin_arm_rsr64("ID_AA64PFR0_EL1") >> 24) & 15;
    if (gic != 1 && gic != 3) return UINT64_MAX;
    return __builtin_arm_rsr64("ICC_SRE_EL1");
}
static uint64_t m13_timer(void) { return __builtin_arm_rsr64("CNTV_CTL_EL0"); }
static uint64_t m13_count(void)
{
    __asm__ volatile("isb" ::: "memory");
    return __builtin_arm_rsr64("CNTVCT_EL0");
}
static void m13_publish(const volatile void *p)
{
    __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(p) : "memory");
}
#include "umi26_m13.h"

extern int umi26_m13_ready(void);
extern uint64_t cpu_ttep;
volatile uint64_t umi26_m13_sample[8] __attribute__((aligned(128)));
volatile uint64_t umi26_m13_state __attribute__((aligned(128)));
#ifdef UMI26_QEMU_PAIRED
#define M13_CALL ".globl _umi26_m13_hvc\n_umi26_m13_hvc:\n\thvc #0"
#else
#define M13_CALL ".globl _umi26_m13_smc\n_umi26_m13_smc:\n\tsmc #0"
#endif

/* The caller reaches us with IRQs masked. No acknowledgement, wake-up,
 * timer setup, interrupt routing, or writes through the I/O mappings. */
__attribute__((noinline, noreturn)) void
umi26_m13_off(void)
{
    if ((__builtin_arm_rsr64("MPIDR_EL1") & 0xff00ffffffULL) != UMI26_AFFINITY ||
        __builtin_arm_rsr64("CurrentEL") != 4 ||
        __builtin_arm_rsr64("CNTFRQ_EL0") != 19200000 ||
        !(__builtin_arm_rsr64("DAIF") & 128) ||
        umi26_irq_stage || umi26_irq_count || umi26_m13_state ||
        umi26_m13_sample[0] || !umi26_m13_ready())
        for (;;) __asm__ volatile("wfe");
    uintptr_t dist = ml_io_map_with_prot(UMI26_GIC_DIST, UMI26_PAGE_BYTES, VM_PROT_READ);
    uintptr_t rd = ml_io_map_with_prot(UMI26_GIC_RD, M13_RD_BYTES, VM_PROT_READ);
    __asm__ volatile("dsb sy\n\tisb" ::: "memory");
    m13_snapshot(umi26_m13_sample, dist, rd, UMI26_AFFINITY);
    m13_publish(&cpu_ttep);
    m13_publish(&umi26_irq_stage);
    m13_publish(&umi26_irq_count);
    umi26_m13_state = UMI26_BOOT_CPU;
    m13_publish(&umi26_m13_state);
    __asm__ volatile("mov x0, #2\n\tmovk x0, #0x8400, lsl #16\n\t"
                     "mov x1, xzr\n\tmov x2, xzr\n\tmov x3, xzr\n\t" M13_CALL
                     ::: "x0", "x1", "x2", "x3", "memory");
    umi26_m13_state = 0;
    m13_publish(&umi26_m13_state);
    for (;;) __asm__ volatile("wfe");
}

void
pe_init_fiq(void)
{
    umi26_m13_off();
}
#undef M13_CALL
#else
static void irq_write8(uintptr_t a, uint8_t v) { *(volatile uint8_t *)a = v; }
static void irq_write32(uintptr_t a, uint32_t v) { *(volatile uint32_t *)a = v; }
static void irq_sync(void) { __asm__ volatile("dsb sy\n\tisb" ::: "memory"); }
static uint64_t irq_ticks(void) { return __builtin_arm_rsr64("CNTVCT_EL0"); }
#include "umi26_irq.h"

static bool split_eoi;
extern void umi26_progress(unsigned stage);

#if defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
#include "umi26_m16.h"
#elif defined(UMI26_M14) || defined(UMI26_M15)
#include "umi26_m14.h"
#else
#ifdef UMI26_QEMU_VIRT
/* Exercise the CPU's exception vectors before the rest of IOKit starts.
 * This test is excluded from the UMI build. Never call it on a phone. */
void
umi26_irq_selftest(void)
{
    if (!(__builtin_arm_rsr64("DAIF") & 128) || umi26_irq_stage != 5)
        __builtin_trap();
    /* arm_init has installed the bootstrap thread, but the scheduler has
     * not published it yet. IRQ time accounting needs the active thread. */
    processor_t cpu = current_processor();
    thread_t boot = current_thread();
    if (!boot || cpu->active_thread) __builtin_trap();
    /* The startup code still runs on the normal interrupt stack. Give
     * exception entry its own stack until the diagnostic returns. */
    static uint8_t irq_stack[32768] __attribute__((aligned(16384)));
    cpu_data_t *cdp = getCpuDatap();
    void *old_sp = cdp->istackptr;
    vm_offset_t old_top = cdp->intstack_top;
    cdp->istackptr = irq_stack + sizeof(irq_stack);
    cdp->intstack_top = (vm_offset_t)cdp->istackptr;
    cpu->active_thread = boot;
    uint64_t deadline = __builtin_arm_rsr64("CNTV_CVAL_EL0");
    for (unsigned i = 0; i < 3; ++i) {
        uint64_t start = irq_ticks();
        __builtin_arm_wsr64("CNTV_CVAL_EL0", start + 192000);
        __builtin_arm_wsr64("CNTV_CTL_EL0", 1);
        __asm__ volatile("isb\n\tmsr DAIFClr, #2\n\tisb" ::: "memory");
        while (umi26_irq_count == i && irq_ticks() - start < 19200000) {}
        __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
        if (umi26_irq_count != i + 1 || irq_ticks() - start < 192000)
            __builtin_trap();
    }
    __builtin_arm_wsr64("CNTV_CVAL_EL0", deadline);
    irq_sync();
    cpu->active_thread = NULL;
    cdp->istackptr = old_sp;
    cdp->intstack_top = old_top;
}
#endif

static void
umi26_handle_irq(void *target, void *ref, void *nub, int source)
{
    (void)target; (void)ref; (void)nub; (void)source;
    uint64_t ack = __builtin_arm_rsr64("ICC_IAR1_EL1");
    uint32_t id = ack & 0xffffff;
    if (id >= 1020 && id <= 1023) return;
    if (id == UMI26_VTIMER) {
        getCpuDatap()->cpu_decrementer = -1;
        rtclock_intr(TRUE);
    }
    irq_sync();
    __builtin_arm_wsr64("ICC_EOIR1_EL1", ack);
    if (split_eoi) {
        __asm__ volatile("isb" ::: "memory");
        __builtin_arm_wsr64("ICC_DIR_EL1", ack);
    }
    irq_sync();
    if (id != UMI26_VTIMER) __builtin_trap();
    ++umi26_irq_count;
}

#ifdef UMI26_QEMU_PAIRED
/* QEMU virt only. End this test before the first GIC access. CPU 0
 * independently checks both the final heartbeat and PSCI power state. */
volatile uint64_t umi26_paired_state;
/* QEMU fault injection only. Stall after stage 4 but before CPU_OFF. */
volatile uint64_t umi26_paired_hold;
__attribute__((noinline, noreturn)) void
umi26_paired_off(void)
{
    if ((__builtin_arm_rsr64("MPIDR_EL1") & 0xff00ffffffULL) != UMI26_AFFINITY ||
        __builtin_arm_rsr64("CurrentEL") != 4 ||
        __builtin_arm_rsr64("CNTFRQ_EL0") != 19200000 ||
        umi26_irq_stage || umi26_irq_count)
        __builtin_trap();
    __asm__ volatile("msr daifset, #15" ::: "memory");
    if (umi26_paired_hold)
        for (;;) __asm__ volatile("wfe");
    umi26_paired_state = UMI26_AFFINITY;
    __asm__ volatile("dc cvac, %0\n\tdsb sy\n\tmov x0, #2\n\t"
                     "movk x0, #0x8400, lsl #16\n\thvc #0"
                     :: "r"(&umi26_paired_state) : "x0", "x1", "x2", "x3", "memory");
    /* CPU_OFF must never return. */
    __builtin_trap();
}
#endif

#ifdef UMI26_M12
#if defined(UMI26_QEMU_VIRT) || defined(UMI26_QEMU_PAIRED) || UMI26_AFFINITY != 0x700
#error "M12 requires the UMI core 7 affinity and SMC conduit"
#endif
extern int umi26_m12_ready(void);
extern uint64_t cpu_ttep;
/* Separate from the QEMU state. The value means CPU_OFF was requested.
 * CPU 0 must also observe the final progress record and actual power state. */
volatile uint64_t umi26_m12_state __attribute__((aligned(128)));
__attribute__((noinline, noreturn)) void
umi26_m12_off(void)
{
    __asm__ volatile("msr daifset, #15\n\tisb" ::: "memory");
    if ((__builtin_arm_rsr64("MPIDR_EL1") & 0xff00ffffffULL) != UMI26_AFFINITY ||
        __builtin_arm_rsr64("CurrentEL") != 4 ||
        __builtin_arm_rsr64("CNTFRQ_EL0") != 19200000 ||
        umi26_irq_stage || umi26_irq_count || umi26_m12_state || !umi26_m12_ready())
        for (;;) __asm__ volatile("wfe");
    /* Flush the remaining evidence before publishing the final marker.
     * The two live progress lines were already cleaned by umi26_progress. */
    __asm__ volatile("dc cvac, %0\n\tdc cvac, %1\n\tdc cvac, %2\n\tdsb sy"
                     :: "r"(&cpu_ttep), "r"(&umi26_irq_stage), "r"(&umi26_irq_count)
                     : "memory");
    umi26_m12_state = UMI26_BOOT_CPU;
    __asm__ volatile("dc cvac, %0\n\tdsb sy\n\tmov x0, #2\n\t"
                     "movk x0, #0x8400, lsl #16\n\tmov x1, xzr\n\t"
                     "mov x2, xzr\n\tmov x3, xzr\n\tsmc #0"
                     :: "r"(&umi26_m12_state) : "x0", "x1", "x2", "x3", "memory");
    /* CPU_OFF returned. Revoke the marker and park without entering the
     * panic console or touching the interrupt controller. */
    umi26_m12_state = 0;
    __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(&umi26_m12_state) : "memory");
    for (;;) __asm__ volatile("wfe");
}
#endif

void
pe_init_fiq(void)
{
#ifdef UMI26_M12
    umi26_m12_off();
#elif defined(UMI26_QEMU_PAIRED)
    umi26_paired_off();
#endif
    uint64_t mpidr = __builtin_arm_rsr64("MPIDR_EL1");
    if (umi26_irq_stage || (mpidr & 0xff00ffffffULL) != UMI26_AFFINITY ||
        __builtin_arm_rsr64("CNTFRQ_EL0") != 19200000 ||
        !(__builtin_arm_rsr64("ICC_SRE_EL1") & 1))
        __builtin_trap();
    umi26_irq_stage = 1;
    uintptr_t dist = ml_io_map(UMI26_GIC_DIST, 0x10000);
    uintptr_t rd = ml_io_map(UMI26_GIC_RD, UMI26_RD_BYTES);
    uintptr_t frame;
    if (!dist || !rd || !umi26_find_frame(rd, UMI26_AFFINITY, &frame))
        __builtin_trap();
    umi26_irq_stage = 2;
#ifdef UMI26_QEMU_VIRT
    /* A cold virt machine has no firmware core setting up the distributor. */
    irq_write32(dist, irq_read32(dist) | UMI26_GICD_READY);
    irq_sync();
#endif
    if (!umi26_wait_clear(dist, 1u << 31) ||
        (irq_read32(dist) & UMI26_GICD_READY) != UMI26_GICD_READY)
        __builtin_trap();
    umi26_irq_stage = 3;
    __builtin_arm_wsr64("CNTV_CTL_EL0", 2);
    irq_sync();
    split_eoi = (__builtin_arm_rsr64("ICC_CTLR_EL1") & 2) != 0;
    ml_install_interrupt_handler(NULL, 0, NULL, umi26_handle_irq, NULL);
    if (!umi26_enable_timer(frame)) __builtin_trap();
    umi26_irq_stage = 4;
    __builtin_arm_wsr64("ICC_PMR_EL1", 0xff);
    __builtin_arm_wsr64("ICC_IGRPEN1_EL1", 1);
    irq_sync();
    if (!(__builtin_arm_rsr64("ICC_IGRPEN1_EL1") & 1))
        __builtin_trap();
    umi26_irq_stage = 5;
    umi26_progress(5);
}
#endif /* M14 or M15 */
#endif /* UMI26_M13 */
