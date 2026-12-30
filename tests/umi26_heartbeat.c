/* Exercise the production M9 supervisor with synthetic pages and a peer.
 * No firmware or address from the phone is accessed by this test. */
#define UMI26_M8_MODEL
#define UMI26_HEARTBEAT 1
#define UMI26_M9_MODEL
#include "umi26_memory.c"
static uint64_t now;
#define CNTVCT_EL0 now
#define CNTFRQ_EL0 19200000ULL
#define READ_SYSREG(r) (r)
#ifdef UMI26_HANDOFF
static volatile uint64_t *m11_tables(void);
static volatile uint8_t *m11_input(void);
static const uint8_t m9_program[6144] = {1,2,3,4,5,6,7,8};
#else
static const uint8_t m9_program[] = {1,2,3,4,5,6,7,8};
#endif
static uint64_t m9_length(void) { return sizeof(m9_program); }
static volatile struct m9_box *m9_data(void);
static volatile uint8_t *m9_code(void);
static int m8_identity(uint64_t,int);
static void m8_sync(uint64_t,uint64_t,int);
static int m9_platform(void);
static int m9_state(void);
static int m9_start(uint64_t);
static void m9_pause(efi_boot_services *);
#if defined(UMI26_MMU_TEST) && !defined(UMI26_HANDOFF)
static volatile uint64_t *m10_tables(void);
#endif
#include "../loader/umi26_heartbeat.h"

enum test_mode { GOOD, ENVIRONMENT, CORE_BUSY, BAD_PA, REFUSED, BAD_CODE, MISSING,
                 WRONG_PC, WRONG_CPU, WRONG_EL, STALE_TOKEN, SKIPPED, EARLY, FUTURE,
                 EARLY_DONE, DONE_LOST, BUSY_OFF, OFF_CHANGED, DATA_DENIED, CODE_XP,
                 FREE_FAILED, RESTORE_FAILED, BAD_DONE, TABLE_CORRUPT, BAD_LAST_PAGE, MMU_DISABLED, WRONG_GRANULE,
                 WRONG_ROOT, AT_FAILED, WRONG_PHYSICAL, FAILED_BEAT, MMU_LEFT_ON,
                 WRONG_RETURN, BAD_RESTORE, TRAP, NO_DC, NO_IC, BAD_ROOT0, BAD_ARG, BAD_TREE, BAD_MAIR,
                 BAD_SYNDROME, BAD_FAR, BAD_ELR, INPUT_CHANGED };
static enum test_mode mode;
static struct m9_box box;
static uint8_t code[sizeof(m9_program)];
static unsigned held, states, launches, frees;

static volatile struct m9_box *m9_data(void) { assert(held == 2); return &box; }
static volatile uint8_t *m9_code(void) { assert(held == 2); return code; }
#ifdef UMI26_HANDOFF
static uint64_t tables[M11_WORDS];
static uint8_t fixture[M11_INPUT_LEN];
static volatile uint64_t *m11_tables(void) { assert(held == 2); return tables; }
static volatile uint8_t *m11_input(void) { assert(held == 2); return fixture; }
#elif defined(UMI26_MMU_TEST)
static uint64_t tables[M10_WORDS];
static volatile uint64_t *m10_tables(void) { assert(held == 2); return tables; }
#endif
static int m8_identity(uint64_t p, int w)
{
    assert(w && ((p >= M9_CODE && p < M9_CODE + M9_SIZE) || (p >= M9_DATA && p < M9_DATA + M9_DATA_BYTES)));
    if (mode == BAD_LAST_PAGE && p == M9_DATA + M9_DATA_BYTES - 4096) return 0;
    return mode != BAD_PA;
}
static void m8_sync(uint64_t p, uint64_t n, int inv)
{
    assert(held == 2);
    if (inv) assert(p == (uintptr_t)&box.beat && n == 128);
#ifdef UMI26_HANDOFF
    assert(!inv);
    if (mode == TABLE_CORRUPT && p == (uintptr_t)tables && tables[0])
        tables[M11_WORDS - 1] = 3;
#elif defined(UMI26_MMU_TEST)
    if (mode == TABLE_CORRUPT && p == (uintptr_t)tables && tables[129])
        tables[M10_WORDS-1] = 3;
#endif
    if (mode == BAD_CODE && p == (uintptr_t)code && code[0]) code[7] ^= 1;
}
static int m9_platform(void) { return mode != ENVIRONMENT; }
static int m9_state(void)
{
    if (++states == 1) return mode == CORE_BUSY ? 0 : 1;
    assert(box.done == box.token && box.ack == 5);
    if (mode == BUSY_OFF || (mode == OFF_CHANGED && states > 2)) return 0;
    return 1;
}
static int m9_start(uint64_t token)
{
    assert(++launches == 1 && token == box.token && token && !box.ack);
    assert(!memcmp(code,m9_program,sizeof(code)));
#ifdef UMI26_HANDOFF
    unsigned valid = 0;
    for (unsigned j = 0; j < M11_WORDS; ++j) valid += !!tables[j];
    assert(valid == 9);
    assert(tables[0] == 0x14000c003ULL && tables[2048 + 7] == 0x140010003ULL);
    assert(tables[4096 + 129] == 0x140014003ULL && tables[6144 + 3] == 0x140014003ULL);
    assert(tables[6144 + 34] == 0x140018003ULL);
    assert(tables[8192 + 1024] == (M9_CODE | (1ULL<<54) | 0x783));
    assert(tables[10240] == (M9_DATA | (3ULL<<53) | 0x703));
    assert(tables[10240 + 16] == (M11_INPUT | (3ULL<<53) | 0x783));
    assert(!tables[10240 + 17] && tables[10240 + 20] == (0x140050000ULL | (3ULL<<53) | 0x783));
    assert(m11_check(fixture, token));
#elif defined(UMI26_MMU_TEST)
    unsigned valid = 0;
    for (unsigned j=0; j<M10_WORDS; ++j) valid += !!tables[j];
    assert(valid == 5);
    assert(tables[129] == 0x140008003ULL && tables[160] == 0x14000c003ULL);
    assert(tables[2048 + 1024] == (M9_CODE | (1ULL<<54) | 0x783));
    assert(tables[2048 + 1025] == tables[2048 + 1024]);
    assert(tables[4096] == (M9_DATA | (3ULL<<53) | 0x703));
#endif
    return mode == REFUSED ? -1 : 0;
}
static void m9_pause(efi_boot_services *bs)
{
    (void)bs;
    now += CNTFRQ_EL0 / 10;
    if (mode == MISSING) return;
    if (mode == TRAP) { box.spare[7] = 1; return; }
    if (box.ack == 5) {
#ifdef UMI26_MMU_TEST
        box.spare[4] = 0x30 | (mode == MMU_LEFT_ON);
        box.spare[5] = mode == WRONG_RETURN ? M9_DATA : M9_CODE;
#ifdef UMI26_HANDOFF
        box.pc = M11_HIGH_CODE + 2048 + (mode == BAD_ELR ? 4 : 0);
        box.affinity = M11_GUARD + (mode == BAD_FAR);
        box.el = 0x96000007 + (mode == BAD_SYNDROME);
        if (mode == INPUT_CHANGED) fixture[128] = 1;
#endif
        box.spare[6] = mode == BAD_RESTORE ? 0 : 0x30;
#endif
        if (mode != DONE_LOST) box.done = box.token + (mode == BAD_DONE);
        return;
    }
    assert(box.ack == box.beat);
    box.beat += mode == SKIPPED ? 2 : 1;
#ifdef UMI26_HANDOFF
    box.pc = mode == WRONG_PC ? M9_CODE : M11_HIGH_CODE;
    box.spare[0] = mode == NO_DC ? 0x1001 : mode == NO_IC ? 5 : mode == MMU_DISABLED ? 0x1004 : 0x1005;
    box.spare[1] = M11_REGIME ^ ((uint64_t)(mode == WRONG_GRANULE) << 30);
    box.spare[2] = mode == WRONG_ROOT ? M9_DATA : M11_ROOT1;
    box.spare[3] = mode == AT_FAILED ? 1 : mode == WRONG_PHYSICAL ? M9_DATA : M9_CODE;
    box.spare[4] = M11_ARG_VA + (mode == BAD_ARG);
    box.spare[5] = M11_TREE_VA + (mode == BAD_TREE);
    box.spare[6] = M11_ROOT0 + (mode == BAD_ROOT0);
    box.spare[8] = mode == BAD_MAIR ? 0x44 : 0xff;
    if (mode == FAILED_BEAT && box.beat == 4) box.spare[0] = 0;
#elif defined(UMI26_MMU_TEST)
    box.pc = mode == WRONG_PC ? M9_CODE : M10_ALIAS;
    box.spare[0] = mode != MMU_DISABLED;
    box.spare[1] = M10_TCR ^ ((uint64_t)(mode == WRONG_GRANULE) << 15);
    box.spare[2] = mode == WRONG_ROOT ? M9_DATA : M10_ROOT;
    box.spare[3] = mode == AT_FAILED ? 1 : mode == WRONG_PHYSICAL ? M10_ALIAS : M9_CODE;
    if (mode == FAILED_BEAT && box.beat == 4) box.spare[0] = 0;
#else
    box.pc = M9_CODE + (mode == WRONG_PC ? 4 : 0);
#endif
    box.affinity = mode == WRONG_CPU ? 0 : M9_TARGET;
    box.el = mode == WRONG_EL ? 8 : 4;
    box.echo = box.token - (mode == STALE_TOKEN);
    box.ticks = now - (mode == EARLY) + (mode == FUTURE);
    if (mode == EARLY_DONE) box.done = box.token;
}
static uint64_t map9(uint64_t *size, void *map, uint64_t *key, uint64_t *stride, uint32_t *ver)
{
    *key = 1;
    *ver = 1;
    *stride = sizeof(efi_memory_descriptor);
    efi_memory_descriptor d[2] = {
        {.phys_start=M9_CODE,.pages=4,.type=M9_LOADER_CODE},
        {.phys_start=M9_DATA,.pages=M9_DATA_BYTES >> 12,.type=EfiLoaderData}
    };
    if (mode == CODE_XP) d[0].attribute = 0x4000;
    if (frees && mode == RESTORE_FAILED) d[1].type = EfiLoaderData;
    else if (held < 2) d[1].type = EfiConventionalMemory;
    if (!held) d[0].type = EfiConventionalMemory;
    if (!held && !frees) {
        d[0].phys_start = UMI26_TRIAL_BASE;
        d[0].pages = UMI26_TRIAL_PAGES;
        *size = *stride;
    } else *size = 2 * *stride;
    memcpy(map, d, *size);
    return 0;
}
static uint64_t alloc9(int kind,int type,uint64_t pages,uint64_t *p)
{
    assert(kind == AllocateAddress && pages == (held ? M9_DATA_BYTES >> 12 : 4) && held < 2);
    assert(type == (held ? EfiLoaderData : M9_LOADER_CODE));
    assert(*p == (held ? M9_DATA : M9_CODE));
    if (held && mode == DATA_DENIED) return 1;
    ++held;
    return 0;
}
static uint64_t free9(uint64_t p,uint64_t pages)
{
    assert(held && p == (held == 2 ? M9_DATA : M9_CODE) && pages == (held == 2 ? M9_DATA_BYTES >> 12 : 4));
    if (launches && mode != REFUSED) assert(states == 3 && m9_beats == 5);
    --held;
    ++frees;
    return mode == FREE_FAILED && !held;
}
static uint64_t stall9(uint64_t us) { return us; }
static void check(enum test_mode m,unsigned status,unsigned beats,unsigned released)
{
    mode=m;
    held=states=launches=frees=m9_beats=0;
    umi26_memory_result=M7_NOT_RUN;
    now=1234;
    memset(&box,0x55,sizeof(box));
    memset(code,0x55,sizeof(code));
    efi_boot_services bs={map9,alloc9,free9,stall9};
    umi26_heartbeat_once(&bs);
    umi26_heartbeat_once(&bs);
    assert(umi26_memory_result==status && m9_beats==beats && frees==released);
    if (!status) {
        assert(launches==1 && !held);
#ifdef UMI26_HANDOFF
        for (unsigned j=0; j<M11_WORDS; ++j) assert(!tables[j]);
        for (unsigned j=0; j<M11_INPUT_LEN; ++j) assert(!fixture[j]);
#elif defined(UMI26_MMU_TEST)
        for (unsigned j=0; j<M10_WORDS; ++j) assert(!tables[j]);
#endif
        for(unsigned j=0;j<sizeof(box);++j) assert(!((uint8_t *)&box)[j]);
        for(unsigned j=0;j<sizeof(code);++j) assert(!code[j]);
    }
    if (mode==CODE_XP || mode==BAD_PA) assert(code[0]==0x55 && !launches);
}
int main(void)
{
    check(GOOD,0,5,2);
    check(ENVIRONMENT,M9_ENV,0,0);
    check(CORE_BUSY,M9_BUSY,0,0);
    check(BAD_PA,M9_MAPPING,0,2);
    check(REFUSED,M9_REFUSED,0,2);
    check(BAD_CODE,M9_COPY,0,2);
    check(MISSING,M9_TIMEOUT,0,0);
    for(enum test_mode m=WRONG_PC;m<=EARLY_DONE;++m) check(m,M9_INVALID,0,0);
    check(DONE_LOST,M9_OFF,5,0);
    check(BUSY_OFF,M9_OFF,5,0);
    check(OFF_CHANGED,M9_QUERY,5,0);
    check(DATA_DENIED,M7_ALLOC,0,1);
    check(CODE_XP,M7_OWNER,0,2);
    check(FREE_FAILED,M7_FREE,5,2);
    check(RESTORE_FAILED,M7_RESTORE,5,2);
    check(BAD_DONE,M9_INVALID,5,0);
#ifdef UMI26_MMU_TEST
    check(TABLE_CORRUPT,M9_COPY,0,2);
    assert(!launches);
    check(BAD_LAST_PAGE,M9_MAPPING,0,2);
    assert(!launches);
    for(enum test_mode m=MMU_DISABLED;m<=WRONG_PHYSICAL;++m) check(m,M9_INVALID,0,0);
    check(FAILED_BEAT,M9_INVALID,3,0);
    for(enum test_mode m=MMU_LEFT_ON;m<=BAD_RESTORE;++m) check(m,M9_INVALID,5,0);
    check(TRAP,M9_INVALID,0,0);
#ifdef UMI26_HANDOFF
    for(enum test_mode m=NO_DC;m<=BAD_MAIR;++m) check(m,M9_INVALID,0,0);
    for(enum test_mode m=BAD_SYNDROME;m<=BAD_ELR;++m) check(m,M9_INVALID,5,0);
    check(INPUT_CHANGED,M9_INVALID,5,2);
    puts("PASS M11 supervisor");
#else
    puts("PASS M10 supervisor");
#endif
#else
    puts("PASS M9: 23 supervisor cases");
#endif
}
