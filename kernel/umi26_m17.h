/* Part of the M16 scheduler setup. Only the bootstrap thread submits work.
 * Each invocation carries a distinct cookie. Never reuse a pending call. */
#define M17_ROUNDS 600u
#define M17_HZ 19200000ULL
#define M17_TIMEOUT (2 * M17_HZ)
volatile uint64_t umi26_m17_rounds[M17_ROUNDS][8] __attribute__((aligned(128)));
static char m17_cookies[M17_ROUNDS];
static volatile unsigned m17_index;
static volatile uint64_t m17_begin, m17_delay, m17_callback;

__attribute__((noinline)) void
umi26_m17_worker(thread_call_param_t token, thread_call_param_t cookie)
{
    uint64_t elapsed = irq_ticks() - m17_begin;
    unsigned i = m17_index;
    thread_t worker = current_thread();
    ++m16_entries;
    if (i >= M17_ROUNDS || m16_entries != i + 1 || m16_flags != 15 ||
        token != &m16_event || cookie != &m17_cookies[i] ||
        !worker || worker == m16_boot || current_processor()->active_thread != worker ||
        ml_at_interrupt_context() || !ml_get_interrupts_enabled() ||
        elapsed < m17_delay || elapsed >= M17_TIMEOUT) return;
    m17_callback = elapsed;
    m16_flags |= 16;
    if (thread_wakeup((event_t)&m16_event) == KERN_SUCCESS) m16_flags |= 32;
}

static void
m17_publish(unsigned i, uint64_t duration, uint64_t interrupts, uint64_t clocks,
            uint64_t before, uint64_t after)
{
    volatile uint64_t *r = umi26_m17_rounds[i];
    r[1] = m17_begin;
    r[2] = m17_callback;
    r[3] = duration;
    r[4] = interrupts;
    r[5] = clocks;
    r[6] = before;
    r[7] = after;
    for (unsigned j = 0; j < 8; j += 2) m16_flush(r + j);
    r[0] = i + 1;
    m16_flush(r);
    umi26_m17_sample[3] += interrupts;
    umi26_m17_sample[5] = i + 1;
    m16_elapsed = m17_begin + duration - m16_start;
}

__attribute__((noinline, noreturn)) void
umi26_m17_after_spllo(void)
{
    if (m16_flags != 3 || current_thread() != m16_boot || ml_at_interrupt_context() ||
        !ml_get_interrupts_enabled()) umi26_m17_off(26);
    thread_call_t work = thread_call_allocate_with_options(umi26_m17_worker, &m16_event,
        THREAD_CALL_PRIORITY_HIGH, THREAD_CALL_OPTIONS_ONCE);
    if (!work) umi26_m17_off(26);
    unsigned scale = 1;
#ifdef UMI26_QEMU_PAIRED
    uint64_t mode = umi26_m17_sample[7];
    if (mode == 2) scale = 5;
#endif
    unsigned status = 0;
    for (unsigned i = 0; i < M17_ROUNDS; ++i) {
        m17_index = i;
        m16_flags = 7;
        m17_callback = 0;
        m17_delay = (1 + i % 3) * (M17_HZ / 20) * scale;
        uint64_t delay = m17_delay;
        void *cookie = &m17_cookies[i];
#ifdef UMI26_QEMU_PAIRED
        if (i == 7 && mode == 1) delay = 2 * M17_TIMEOUT;
        if (i == 7 && mode == 3) cookie = &m17_cookies[i - 1];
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
        m17_begin = irq_ticks();
        if (!i) m16_start = m17_begin;
        uint64_t now = mach_absolute_time();
        if (assert_wait_deadline((event_t)&m16_event, THREAD_UNINT,
            now + M17_TIMEOUT) != THREAD_WAITING) {
            status = 26;
            break;
        }
        if (!thread_call_enter1_delayed(work, cookie, now + delay)) m16_flags |= 8;
        wait_result_t result = thread_block(THREAD_CONTINUE_NULL);
        bool canceled = thread_call_cancel_wait(work);
        __asm__ volatile("msr DAIFSet, #2\n\tisb" ::: "memory");
        uint64_t after = thread_c_switch(m16_boot);
        irq = umi26_irq_count - irq;
        clocks = getCpuDatap()->cpu_stat.timer_cnt - clocks;
        uint64_t duration = irq_ticks() - m17_begin;
        __asm__ volatile("msr DAIFClr, #2\n\tisb" ::: "memory");
        bool resumed = current_thread() == m16_boot && current_processor()->active_thread == m16_boot &&
            !ml_at_interrupt_context() && ml_get_interrupts_enabled() && after > before;
#ifdef UMI26_QEMU_PAIRED
        if (i == 7 && (mode == 1 || mode == 3) &&
            (result != THREAD_TIMED_OUT || canceled != (mode == 1) || !resumed ||
             duration < M17_TIMEOUT || m16_entries != i + (mode == 3))) umi26_m17_off(15);
#endif
        if (result == THREAD_AWAKENED && resumed && !canceled && m16_entries == i + 1 &&
            m17_callback >= m17_delay && m17_callback <= duration && duration < M17_TIMEOUT)
            m16_flags |= 64;
        if (irq && irq == clocks) m16_flags |= 128;
        if (m16_flags != 255) {
            status = 26;
            break;
        }
        if (m17_begin + duration - m16_start >= (60 * scale + 25) * M17_HZ) {
            status = 28;
            break;
        }
        m17_publish(i, duration, irq, clocks, before, after);
    }
    if (!thread_call_free(work)) umi26_m17_off(15);
    umi26_m17_off(status);
}
