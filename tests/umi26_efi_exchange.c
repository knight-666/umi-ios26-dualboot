/* AArch64 QEMU virt only. Uses the same RAM addresses, logic and CPU 7
 * instructions as M8, with QEMU's PSCI conduit and affinity. */
#include "efi.h"
#define UMI26_M8_VIRT
#define READ_SYSREG(x) __builtin_arm_rsr64(#x)
static int64_t psci_call(uint64_t, uint64_t, uint64_t, uint64_t);
#ifdef UMI26_HEARTBEAT
#define UMI26_M9_VIRT
#include "umi26_heartbeat.h"
#else
#include "umi26_exchange.h"
#endif

static int64_t psci_call(uint64_t op, uint64_t core, uint64_t entry, uint64_t argument)
{
#if defined(UMI26_HANDOFF) && defined(UMI26_TEST_FAULT)
    /* Test-only damage after CPU 0 checks the tables and fixture. */
    if (op == 0xc4000003) {
#if UMI26_TEST_FAULT == 1
        m11_tables()[M11_SLOT(3, M11_L2(M11_HIGH_CODE))] = 0;
#elif UMI26_TEST_FAULT == 2
        m11_input()[UMI26_DT_BYTES + 96] ^= 4;
#elif UMI26_TEST_FAULT == 3
        m11_input()[144] ^= 1;
#elif UMI26_TEST_FAULT == 4
        m11_tables()[M11_SLOT(5, M11_L3(M11_GUARD))] = M11_INPUT | M11_NX | 0x783;
#endif
        m8_sync(M11_INPUT, M11_INPUT_LEN, 0);
        m8_sync(M11_ROOT0, 6 * M9_SIZE, 0);
    }
#elif defined(UMI26_TEST_MISSING_ALIAS)
    /* Simulate loss of only the executable alias after table validation.
     * Identity vectors must catch the instruction abort without a false beat. */
    if (op == 0xc4000003) {
        volatile uint64_t *p = m10_tables() + M10_ENTRIES + M10_L3(M10_ALIAS);
        *p = 0;
        m8_sync((uintptr_t)p & ~127ULL, 128, 0);
    }
#endif
    register uint64_t x0 __asm__("x0") = op, x1 __asm__("x1") = core;
    register uint64_t x2 __asm__("x2") = entry, x3 __asm__("x3") = argument;
    __asm__ volatile("hvc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3)
        :: "x4","x5","x6","x7","x8","x9","x10","x11","x12","x13","x14","x15","x16","x17","memory");
    return (int64_t)x0;
}

efi_status EFIAPI efi_main(efi_handle image, efi_system_table *st)
{
    (void)image;
#ifdef UMI26_HEARTBEAT
    umi26_heartbeat_once(st->bs);
#ifdef UMI26_MMU_TEST
#ifdef UMI26_HANDOFF
    char16 line[] = L"UMI26-M11=00-0\r\n";
#else
    char16 line[] = L"UMI26-M10=00-0\r\n";
#endif
    line[13] += m9_beats;
#else
    char16 line[] = L"UMI26-M9=00-0\r\n";
    line[12] += m9_beats;
#endif
#else
    umi26_exchange_once(st->bs);
    char16 line[] = L"UMI26-M8=00-0\r\n";
    line[12] += m8_rounds;
#endif
    line[sizeof(line) / sizeof(*line) - 7] += umi26_memory_result / 10;
    line[sizeof(line) / sizeof(*line) - 6] += umi26_memory_result % 10;
    st->con_out->output_string(st->con_out, line);
    st->rt->reset_system(2, 0, 0, NULL);
    return 0;
}
