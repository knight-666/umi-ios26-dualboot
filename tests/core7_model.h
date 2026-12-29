/* Host-only PSCI service model. Keep all firmware instructions out. */
#define UMI26_MODEL 1
#define ID_AA64ISAR1_EL1 (1ULL << 4)
#define PSCI_CPU_ON 0xc4000003u
#define PSCI_AFFINITY_INFO 0xc4000004u
static unsigned scenario, launches, polls;
static uint64_t ticket;
static void umi26_entry7(void) { assert(0 && "never call the target on the loader"); }
static int umi26_prepare7(void) { return scenario != 1; }
static void umi26_pause7(void)
{
    polls++;
    if (scenario != 11) ticks += 19200;
    assert(polls <= 2000);
}
static void umi26_refresh7(void);
static int64_t psci_call(uint64_t function, uint64_t target, uint64_t addr, uint64_t arg)
{
    assert(target == 0x700);
    if (function == PSCI_CPU_ON) {
        assert(++launches == 1 && addr == (uintptr_t)umi26_entry7 && arg != 0);
        ticket = arg;
        return scenario == 4 ? -3 : 0;
    }
    assert(function == PSCI_AFFINITY_INFO && !addr && !arg);
    if (!launches) return scenario == 2 ? 0 : scenario == 3 ? -1 : scenario == 12 ? 2 : 1;
    if (scenario == 8) return -2;
    return scenario == 7 || polls < 4 ? 0 : 1;
}

#include "umi26_observe.h"
#include "umi26_core7.h"

static void umi26_refresh7(void)
{
    if (polls < 2 || scenario == 5 || scenario == 11) return;
    umi26_reply7.mpidr = scenario == 9 ? 0x80000600 : 0x80000700;
    umi26_reply7.el = scenario == 13 ? 8 : 4;
    umi26_reply7.mmfr = scenario == 14 ? 0 : 1 << 20;
    umi26_reply7.isar1 = 1ULL << 28;
    umi26_reply7.cookie = scenario == 6 ? ticket ^ 1 : ticket;
    umi26_reply7.off_returned = scenario == 10;
}
