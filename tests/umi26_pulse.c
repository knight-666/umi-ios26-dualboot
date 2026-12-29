/* Timer and cache operations are simulated. The callbacks and loader
 * decision are compiled from the production diagnostic and staged loader. */
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include "watch_types.inc"

#define UMI26_HOST_TEST
#define NSEC_PER_SEC 1000000000
#define STARTUP(subsystem, rank, function)
typedef void *thread_call_param_t;
typedef void (*thread_call_t)(void *, void *);
static uint64_t now, pending;
static unsigned writes, logs;

static void publish_line(const volatile void *p) { assert(p); ++writes; }
static thread_call_t thread_call_allocate(thread_call_t f, void *p) { assert(!p); return f; }
static void clock_interval_to_deadline(unsigned count, unsigned scale, uint64_t *result)
{
    assert(count == 10 && scale == NSEC_PER_SEC);
    *result = now + count;
}
static void thread_call_enter_delayed(thread_call_t f, uint64_t deadline)
{
    assert(f && !pending);
    pending = deadline;
}

#include "../kernel/umi26_live.c"

void umi26_trust_sample(char *log)
{
    umi26_service_lines(log, UMI26_ABSENT, UMI26_ABSENT);
}

static void log_of_hung_kernel(const struct kernel_live *live, uint64_t slide)
{
    assert(!slide && live->heartbeat == 12);
    assert(*(const uint32_t *)(uintptr_t)live->log_len == live->log_head);
    ++logs;
}

int main(void)
{
    struct kernel_live snapshot;
    const struct kernel_live *live = &snapshot;
    _Static_assert(sizeof(snapshot) == 96, "wire size");
    int arrived = 1, status = 0;
    uint64_t last_beat_at = 0, last_beat = 0, slide = 0;
    umi26_live.beat = 2;
    umi26_live.used = 32;
    umi26_progress(3);
    umi26_progress(4);
    umi26_progress(5);
    start_pulse();
    assert(umi26_live.beat == 6 && pending == 10);
    assert(!memcmp(umi26_live.lines + 80, "UMI: RNG ready \n", 16));
    assert(!memcmp(umi26_live.lines + 96, "IMG4  missing  \nAMFI  missing  \n", 32));
    for (now = 0; now <= 110; ++now) {
        if (now == 61) umi26_live.stop = 1;
        if (pending == now) {
            pending = 0;
            pulse_call(NULL, NULL);
        }
        memcpy(&snapshot, &umi26_live, sizeof(snapshot));
        assert(snapshot.magic == KERNEL_LIVE_MAGIC && snapshot.magic2 == KERNEL_LIVE_MAGIC2);
        assert(snapshot.heartbeat == 6 + (now <= 60 ? now / 10 : 6));
        assert(umi26_live.used == 128);
#define READ_SYSREG(reg) now
#define seconds_since(t) (now - (t))
#include "watch_poll.inc"
        assert(status == (now < 110 ? 0 : OTHER_CPU_HUNG));
    }
    assert(!pending && logs == 1 && writes == 17);
    puts("PASS: six scheduled pulses, stop flag cancels rearm, loader sees 50s silence");
}
