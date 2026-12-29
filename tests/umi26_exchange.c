/* Host side of M8. Inject faults at the firmware and peer boundaries. */
#define UMI26_M8_MODEL
#include "umi26_memory.c"
enum mode { NORMAL, WRONG_PLATFORM, BUSY, BAD_PAGE, DENIED, SILENT, STALE, CORRUPT,
            WRONG_CORE, WRONG_EL, NO_OFF, BAD_STATE, OFF_CHANGED, BAD_INPUT };
static enum mode mode;
static uint64_t tick, seed;
static unsigned starts, states, replies;
#define CNTVCT_EL0 tick
#define CNTFRQ_EL0 19200000ULL
#define READ_SYSREG(r) (r)
static volatile struct m8_slot *m8_at(unsigned);
static void m8_sync(uint64_t, uint64_t, int);
static void m8_pause(efi_boot_services *);
static int m8_identity(uint64_t p, int w) { assert(p && w); return mode != BAD_PAGE; }
static int m8_platform(void) { return mode != WRONG_PLATFORM; }
static int m8_state(void)
{
    ++states;
    if (states == 1) return mode == BUSY ? 0 : 1;
    if (mode == BAD_STATE) return -1;
    if (mode == NO_OFF || (mode == OFF_CHANGED && states == 3)) return 0;
    return 1;
}
static int m8_start(uint64_t token)
{
    assert(++starts == 1 && requests == 1 && reads == 2 && !releases);
    seed = token;
    return mode == DENIED ? -1 : 0;
}
#include "../loader/umi26_exchange.h"
static struct m8_slot boxes[3];
static volatile struct m8_slot *m8_at(unsigned i)
{
    assert(i < 3 && reads == 2 && !releases);
    return &boxes[i];
}
static void m8_sync(uint64_t p, uint64_t len, int inv)
{
    assert(len == 128 || len == 256);
    if (inv) assert(len == 128);
    if (mode == BAD_INPUT && p == (uintptr_t)boxes && len == 128) boxes[0].input[3] ^= 1;
}
static uint64_t stall(uint64_t n) { return n; }
static void m8_pause(efi_boot_services *bs)
{
    (void)bs;
    tick += 9600;
    if (replies >= 3 || mode == SILENT) return;
    struct m8_slot *s = &boxes[replies];
    assert(s->request == seed + replies && !s->response);
    if (replies < 2) assert(!boxes[replies+1].request);
    for (unsigned j = 0; j < 8; ++j) s->output[j] = ~s->input[j] ^ s->request;
    s->affinity = mode == WRONG_CORE ? 0x600 : 0x700;
    s->level = mode == WRONG_EL ? 8 : 4;
    s->response = mode == STALE ? seed - 1 : s->request;
    if (mode == CORRUPT && replies == 2) s->output[7] ^= 1;
    ++replies;
}
static void run(enum mode m, enum fault f, unsigned code, unsigned rounds, unsigned freed)
{
    efi_boot_services bs = {read_map, claim, release, stall};
    mode = m;
    scenario = f;
    tick = 1234;
    reads = requests = releases = starts = states = replies = m8_rounds = 0;
    umi26_memory_result = M7_NOT_RUN;
    memset(boxes, 0xa5, sizeof(boxes));
    umi26_exchange_once(&bs);
    umi26_exchange_once(&bs);
    assert(umi26_memory_result == code && m8_rounds == rounds && releases == freed);
    if (code == 0) {
        assert(starts == 1 && states == 3 && reads == 3 && replies == 3);
        for (unsigned i = 0; i < sizeof(boxes); ++i) assert(!((unsigned char *)boxes)[i]);
    }
    if (code == M8_BUSY || code == M8_ENV || code == M7_UNAVAILABLE) assert(!requests);
    if (code == M8_MAPPING || code == M7_OWNER || code == M8_READBACK) assert(!starts);
}
int main(void)
{
    run(NORMAL,CLEAN,0,3,1);
    run(NORMAL,OVERLAP,M7_UNAVAILABLE,0,0);
    run(NORMAL,STILL_FREE,M7_OWNER,0,1);
    run(NORMAL,FREE_ERROR,M7_FREE,3,1);
    run(NORMAL,STILL_OWNED,M7_RESTORE,3,1);
    run(WRONG_PLATFORM,CLEAN,M8_ENV,0,0);
    run(BUSY,CLEAN,M8_BUSY,0,0);
    run(BAD_PAGE,CLEAN,M8_MAPPING,0,1);
    run(DENIED,CLEAN,M8_REFUSED,0,1);
    run(SILENT,CLEAN,M8_TIMEOUT,0,0);
    run(STALE,CLEAN,M8_INVALID,0,0);
    run(CORRUPT,CLEAN,M8_INVALID,2,0);
    run(WRONG_CORE,CLEAN,M8_INVALID,0,0);
    run(WRONG_EL,CLEAN,M8_INVALID,0,0);
    run(NO_OFF,CLEAN,M8_OFF,3,0);
    run(BAD_STATE,CLEAN,M8_QUERY,3,0);
    run(OFF_CHANGED,CLEAN,M8_QUERY,3,0);
    run(BAD_INPUT,CLEAN,M8_READBACK,0,1);
    puts("PASS M8 supervisor: 18 cases");
}
