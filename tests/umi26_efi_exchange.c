/* AArch64 QEMU virt only. Uses the same RAM addresses, logic and CPU 7
 * instructions as M8, with QEMU's PSCI conduit and affinity. */
#include "efi.h"
#define UMI26_M8_VIRT
#define READ_SYSREG(x) __builtin_arm_rsr64(#x)
static int64_t psci_call(uint64_t op, uint64_t core, uint64_t entry, uint64_t argument)
{
    register uint64_t x0 __asm__("x0") = op, x1 __asm__("x1") = core;
    register uint64_t x2 __asm__("x2") = entry, x3 __asm__("x3") = argument;
    __asm__ volatile("hvc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3)
        :: "x4","x5","x6","x7","x8","x9","x10","x11","x12","x13","x14","x15","x16","x17","memory");
    return (int64_t)x0;
}
#ifdef UMI26_HEARTBEAT
#define UMI26_M9_VIRT
#include "umi26_heartbeat.h"
#else
#include "umi26_exchange.h"
#endif

efi_status EFIAPI efi_main(efi_handle image, efi_system_table *st)
{
    (void)image;
#ifdef UMI26_HEARTBEAT
    umi26_heartbeat_once(st->bs);
    char16 line[] = L"UMI26-M9=00-0\r\n";
    line[12] += m9_beats;
#else
    umi26_exchange_once(st->bs);
    char16 line[] = L"UMI26-M8=00-0\r\n";
    line[12] += m8_rounds;
#endif
    line[9] += umi26_memory_result / 10;
    line[10] += umi26_memory_result % 10;
    st->con_out->output_string(st->con_out, line);
    st->rt->reset_system(2, 0, 0, NULL);
    return 0;
}
