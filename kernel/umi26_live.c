/* Single-writer progress channel for the UMI RAM-only experiment. */
#include "umi26_trust.h"
#if defined(KERNEL) || !defined(UMI26_HOST_TEST)
#undef PEXPERT_KERNEL_PRIVATE
#include <kern/clock.h>
#include <kern/startup.h>
#include <kern/thread_call.h>
#include <libkern/crypto/register_crypto.h>
#include <libkern/crypto/crypto_internal.h>
#include "board.h"

static inline void
publish_line(const volatile void *address)
{
    __asm__ volatile("dc cvac, %0\n\tdsb sy" :: "r"(address) : "memory");
}
#endif

/* First 96 bytes are read by the supervising CPU. Keep its stop flag
 * separate from both cache lines updated by the diagnostic. */
struct umi26_channel {
    uint64_t magic;
    volatile uint64_t beat;
    uint64_t text, length, cursor, wrapped, capacity, ring, video;
    volatile uint64_t stop;
    uint64_t version, audio, pad[4];
    volatile uint32_t used;
    uint32_t position;
    uint8_t rolled;
    char lines[129];
};
#define FIELD(f) __builtin_offsetof(struct umi26_channel, f)
_Static_assert(FIELD(beat) == 8 && FIELD(stop) == 72 && FIELD(used) == 128, "live ABI");
#define ADDRESS(f) ((uint64_t)(uintptr_t)&umi26_live.f)
struct umi26_channel umi26_live __attribute__((aligned(64), used)) = {
    .magic = 0x214556494c554e58ULL, .version = 0x324556494c554e58ULL,
    .text = ADDRESS(lines), .length = ADDRESS(used),
    .cursor = ADDRESS(position), .wrapped = ADDRESS(rolled), .capacity = 128,
    /* Exactly 16 bytes per milestone. Only publish the completed prefix. */
    .lines = "UMI: entry OK  \n"
             "UMI: MMU on    \n"
             "UMI: TTBR1 OK  \n"
             "UMI: RAM DT OK \n"
             "UMI: GIC ready \n"
             "UMI: RNG ready \n",
};

#if !defined(UMI26_M16) && !defined(UMI26_M17) && !defined(UMI26_M18)
static thread_call_t pulse_call;
#endif

void
umi26_progress(unsigned stage)
{
    if (stage < 3 || stage > 6 || umi26_live.beat != stage - 1)
        __builtin_trap();
    umi26_live.used = stage * 16;
    publish_line(&umi26_live.used);
    umi26_live.beat = stage;
    publish_line(&umi26_live.beat);
}

#if defined(UMI26_M12) || defined(UMI26_M13) || defined(UMI26_M14) || defined(UMI26_M15) || defined(UMI26_M16) || defined(UMI26_M17) || defined(UMI26_M18)
int
#ifdef UMI26_M18
umi26_m18_ready(void)
#elif defined(UMI26_M17)
umi26_m17_ready(void)
#elif defined(UMI26_M16)
umi26_m16_ready(void)
#elif defined(UMI26_M15)
umi26_m15_ready(void)
#elif defined(UMI26_M14)
umi26_m14_ready(void)
#elif defined(UMI26_M13)
umi26_m13_ready(void)
#else
umi26_m12_ready(void)
#endif
{
    return umi26_live.beat == 4 && umi26_live.used == 64;
}
#endif

#if !defined(UMI26_M16) && !defined(UMI26_M17) && !defined(UMI26_M18)
static void
schedule_pulse(void)
{
    uint64_t deadline;
    clock_interval_to_deadline(10, NSEC_PER_SEC, &deadline);
    thread_call_enter_delayed(pulse_call, deadline);
}

static void
pulse(thread_call_param_t arg, thread_call_param_t unused)
{
    (void)arg;
    (void)unused;
    if (umi26_live.stop)
        return;
    ++umi26_live.beat;
    publish_line(&umi26_live.beat);
    schedule_pulse();
}

#endif
static void
start_pulse(void)
{
    if (umi26_live.beat != 5) __builtin_trap();
#if defined(KERNEL) || !defined(UMI26_HOST_TEST)
    /* EARLY_BOOT rank LAST follows the VM consumer at rank MIDDLE.
     * Check the registration only. Never expose seed or output bytes. */
    if (!g_crypto_funcs || !g_crypto_funcs->random_kmem_ctx_size_fn ||
        !g_crypto_funcs->random_kmem_init_fn || !g_crypto_funcs->random_generate_fn ||
        !g_crypto_funcs->random_uniform_fn)
        __builtin_trap();
#endif
    umi26_progress(6);
    /* Scheduler trials queue their own requests after interrupts are enabled. */
#if !defined(UMI26_M16) && !defined(UMI26_M17) && !defined(UMI26_M18)
    pulse_call = thread_call_allocate(pulse, NULL);
    if (pulse_call == NULL)
        __builtin_trap();
    schedule_pulse();
#endif
    /* Two extra lines in the existing log. Never advance the heartbeat
     * for a registration snapshot. Publish the new length last. */
    umi26_trust_sample(umi26_live.lines + 96);
    publish_line(&umi26_live.lines[96]);
    publish_line(&umi26_live.lines[127]);
    umi26_live.used = 128;
    publish_line(&umi26_live.used);
}
STARTUP(EARLY_BOOT, STARTUP_RANK_LAST, start_pulse);
