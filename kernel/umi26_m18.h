/* One logical CPU. Two independent thread-call groups exchange a fresh
 * cookie each round. Only the second worker can wake the waiting thread. */
#ifdef UMI26_DISK_PROBE
#include "umi26_disk_probe.h"
#define M18_IO_TRIALS DISK_TRIALS
#define m18_io_submit umi26_disk_read
#define m18_io_check umi26_disk_check
#elif defined(UMI26_BLOCK_PROBE)
#include "umi26_block.h"
static unsigned m18_block_trials;
#define M18_IO_TRIALS m18_block_trials
#ifdef UMI26_VOLUME_PROBE
#define m18_io_submit umi26_volume_run
#define m18_io_check umi26_volume_check
#else
#define m18_io_submit umi26_block_submit
#define m18_io_check umi26_block_check
#endif
#endif
#define M18_ROUNDS 600u
#define M18_HZ 19200000ULL
#define M18_TIMEOUT (2 * M18_HZ)
volatile uint64_t umi26_m18_rounds[M18_ROUNDS][8] __attribute__((aligned(128)));
static char m18_lane[2], m18_cookies[M18_ROUNDS][2];
static volatile unsigned m18_index, m18_order;
static volatile uintptr_t m18_sender;
static void *volatile m18_message;
static volatile uint64_t m18_begin, m18_step, m18_first, m18_second;

__attribute__((noinline)) void
umi26_m18_worker(thread_call_param_t token, thread_call_param_t cookie)
{
    unsigned i = m18_index;
    unsigned lane = token == &m18_lane[0] ? 0 : 1;
    thread_t worker = current_thread();
    bool context = worker && worker != m16_boot && current_processor()->active_thread == worker &&
        !ml_at_interrupt_context() && ml_get_interrupts_enabled();
#if defined(UMI26_DISK_PROBE) || defined(UMI26_BLOCK_PROBE)
    /* Finish the read before publishing the first worker's cookie.
     * Both disk operations must run with interrupts enabled. */
    if (context && i < M18_IO_TRIALS && lane == (i & 1) && m16_flags == 15 &&
        token == &m18_lane[lane] && cookie == &m18_cookies[i][lane])
        m18_io_submit(i);
#endif
    /* IRQ masking serializes these few stores on our single XNU CPU.
     * Never call the scheduler or acquire a lock in this section. */
    __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
    uint64_t elapsed = irq_ticks() - m18_begin;
    unsigned entry = ++m16_entries;
    bool wake = false;
    if (context && i < M18_ROUNDS && token == &m18_lane[lane] &&
        cookie == &m18_cookies[i][lane] && elapsed < M18_TIMEOUT) {
        if (lane == (i & 1) && entry == 2 * i + 1 && m16_flags == 15 &&
            elapsed >= m18_step && elapsed < 2 * m18_step) {
            m18_first = elapsed;
            m18_sender = (uintptr_t)worker;
            m18_message = cookie;
            m18_order = lane + 1;
            m16_flags |= 16;
        } else if (lane != (i & 1) && entry == 2 * i + 2 && m16_flags == 31 &&
                   elapsed >= 2 * m18_step && m18_sender != (uintptr_t)worker &&
                   m18_message == &m18_cookies[i][lane ^ 1]) {
            m18_second = elapsed;
            m18_order = (m18_order << 4) | (lane + 1);
            wake = true;
        }
    }
    __asm__ volatile("msr DAIFClr, #2\n\tisb" ::: "memory");
#if defined(UMI26_DISK_PROBE) || defined(UMI26_BLOCK_PROBE)
    if (wake && i < M18_IO_TRIALS) m18_io_check(i);
#endif
    if (wake && thread_wakeup((event_t)&m16_event) == KERN_SUCCESS) m16_flags |= 32;
}

static void
m18_publish(unsigned i, uint64_t duration, uint64_t interrupts, uint64_t clocks,
            uint64_t switches)
{
    volatile uint64_t *r = umi26_m18_rounds[i];
    r[1] = m18_begin;
    r[2] = m18_first;
    r[3] = m18_second;
    r[4] = duration;
    r[5] = interrupts;
    r[6] = clocks;
    r[7] = ((uint64_t)m18_order << 32) | switches;
    for (unsigned j = 0; j < 8; j += 2) m16_flush(r + j);
    r[0] = i + 1;
    m16_flush(r);
    umi26_m18_sample[3] += interrupts;
    umi26_m18_sample[5] = i + 1;
    m16_elapsed = m18_begin + duration - m16_start;
}

__attribute__((noinline, noreturn)) void
umi26_m18_after_spllo(void)
{
    if (m16_flags != 3 || current_thread() != m16_boot || ml_at_interrupt_context() ||
        !ml_get_interrupts_enabled()) umi26_m18_off(26);
    thread_call_t work[2];
    work[0] = thread_call_allocate_with_options(umi26_m18_worker, &m18_lane[0],
        THREAD_CALL_PRIORITY_HIGH, THREAD_CALL_OPTIONS_ONCE);
    if (!work[0]) umi26_m18_off(26);
    work[1] = thread_call_allocate_with_options(umi26_m18_worker, &m18_lane[1],
        THREAD_CALL_PRIORITY_KERNEL, THREAD_CALL_OPTIONS_ONCE);
    if (!work[1]) umi26_m18_off(thread_call_free(work[0]) ? 26 : 15);
    m18_step = M18_HZ / 4;
#ifdef UMI26_QEMU_PAIRED
    uint64_t mode = umi26_m18_sample[7];
    if (mode) m18_step /= 10;
#ifdef UMI26_DISK_PROBE
    if (mode != 2 && mode != 5 && mode != 6) umi26_m18_off(15);
    umi26_disk_init(mode == 5 ? 1 : mode == 6 ? 2 : 0);
#elif defined(UMI26_BLOCK_PROBE)
#ifdef UMI26_VOLUME_PROBE
    if (mode != 2 && mode != 8 && mode != 9) umi26_m18_off(15);
#else
    if (mode != 2 && mode != 7) umi26_m18_off(15);
#endif
    m18_block_trials = umi26_block_init((unsigned)mode);
#endif
#endif
    unsigned status = 0;
    for (unsigned i = 0; i < M18_ROUNDS; ++i) {
#ifdef UMI26_VOLUME_PROBE
        /* The first worker reads up to six sectors on the first dispatch.
         * Use the normal M18 spacing for that pair, then the QEMU short rate. */
        m18_step = i ? M18_HZ / 40 : M18_HZ / 4;
#endif
        unsigned first = i & 1, second = first ^ 1;
        m18_index = i;
        m16_flags = 7;
        m18_first = m18_second = m18_sender = m18_order = 0;
        m18_message = NULL;
        uint64_t delay = 2 * m18_step;
        void *cookie = &m18_cookies[i][second];
#ifdef UMI26_QEMU_PAIRED
        if (i == 7 && mode == 1) delay = 2 * M18_TIMEOUT;
        if (i == 7 && mode == 3) cookie = &m18_cookies[i - 1][second];
        if (i == 7 && mode == 4) {
            __asm__ volatile("msr DAIFSet, #15\n\tisb" ::: "memory");
            for (;;) __asm__ volatile("wfe");
        }
#endif
        __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
        uint64_t before = thread_c_switch(m16_boot);
        uint64_t irq = umi26_irq_count;
        uint64_t clocks = getCpuDatap()->cpu_stat.timer_cnt;
        __asm__ volatile("msr DAIFClr, #2\n\tisb" ::: "memory");
        m18_begin = irq_ticks();
        if (!i) m16_start = m18_begin;
        uint64_t now = mach_absolute_time();
        if (assert_wait_deadline((event_t)&m16_event, THREAD_UNINT,
            now + M18_TIMEOUT) != THREAD_WAITING) {
            status = 26;
            break;
        }
        bool prior_a = thread_call_enter1_delayed(work[first], &m18_cookies[i][first], now + m18_step);
        bool prior_b = thread_call_enter1_delayed(work[second], cookie, now + delay);
        if (!prior_a && !prior_b) m16_flags |= 8;
        wait_result_t result = thread_block(THREAD_CONTINUE_NULL);
        bool cancel_a = thread_call_cancel_wait(work[first]);
        bool cancel_b = thread_call_cancel_wait(work[second]);
        __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
        uint64_t after = thread_c_switch(m16_boot);
        irq = umi26_irq_count - irq;
        clocks = getCpuDatap()->cpu_stat.timer_cnt - clocks;
        uint64_t duration = irq_ticks() - m18_begin;
        __asm__ volatile("msr DAIFClr, #2\n\tisb" ::: "memory");
        bool resumed = current_thread() == m16_boot && current_processor()->active_thread == m16_boot &&
            !ml_at_interrupt_context() && ml_get_interrupts_enabled() && after > before;
#ifdef UMI26_QEMU_PAIRED
        if (i == 7 && (mode == 1 || mode == 3) &&
            (result != THREAD_TIMED_OUT || cancel_a || cancel_b != (mode == 1) || !resumed ||
             duration < M18_TIMEOUT || m16_entries != 2 * i + 1 + (mode == 3) ||
             m16_flags != 31)) umi26_m18_off(15);
#endif
        if (result == THREAD_AWAKENED && resumed && !cancel_a && !cancel_b &&
            m16_entries == 2 * (i + 1) && m18_order == (first ? 0x21 : 0x12) &&
            m18_first < m18_second && m18_second <= duration && duration < M18_TIMEOUT)
            m16_flags |= 64;
        if (irq && irq == clocks) m16_flags |= 128;
        if (m16_flags != 255) {
            status = 26;
            break;
        }
#ifdef UMI26_VOLUME_PROBE
        uint64_t minimum = M18_HZ / 2 + (M18_ROUNDS - 1) * (M18_HZ / 20);
        if (m18_begin + duration - m16_start >= minimum + 25 * M18_HZ) {
#else
        if (m18_begin + duration - m16_start >= M18_ROUNDS * 2 * m18_step + 25 * M18_HZ) {
#endif
            status = 28;
            break;
        }
        m18_publish(i, duration, irq, clocks, after - before);
#ifdef UMI26_BLOCK_PROBE
        /* Finish on the bootstrap thread only after both callbacks drained.
         * Continue ordinary scheduler rounds to exercise the post-close path. */
        if (i + 1 == m18_block_trials) umi26_block_finish();
#endif
    }
#ifdef UMI26_DISK_PROBE
    if (!status) umi26_disk_finish();
#elif defined(UMI26_BLOCK_PROBE)
    if (status) umi26_block_finish();
#endif
    bool freed_a = thread_call_free(work[0]);
    bool freed_b = thread_call_free(work[1]);
    umi26_m18_off(freed_a && freed_b ? status : 15);
}
