/* Only the generic non-Apple, single-core UMI RAM diagnostic. Never
 * supply this object for an Apple monitor or SART-equipped target. */
#include <pexpert/pexpert.h>
#include <pexpert/protos.h>
#include <pexpert/arm64/board_config.h>
#include "board.h"
#include "umi26_early.h"
#include "umi26_platform.h"

#if !defined(ARM64_BOARD_CONFIG_UMI) || !NO_MONITOR || XNU_MONITOR || CONFIG_SPTM || \
    defined(APPLE_ARM64_ARCH_FAMILY) || !defined(__ARM_16K_PG__) || !HAS_GIC_V3
#error "Unsupported platform for the generic UMI diagnostic"
#endif

extern uint64_t cpu_ttep;
extern void umi26_progress(unsigned stage);
static bool translation_checked;

/* Only the non-monitor XNU configuration is supported. At the TTBR1
 * handoff validate actual CPU state before continuing on the new map. */
void
ml_enable_monitor(void)
{
    uint64_t el, control, tcr, ttbr;
    __asm__ volatile("isb\n\tmrs %0, CurrentEL\n\tmrs %1, SCTLR_EL1\n\t"
                     "mrs %2, TCR_EL1\n\tmrs %3, TTBR1_EL1"
                     : "=r"(el), "=r"(control), "=r"(tcr), "=r"(ttbr) :: "memory");
    if (!umi26_translation_ok(el, control, tcr, ttbr, cpu_ttep))
        __builtin_trap();
    translation_checked = true;
    umi26_progress(3);
}

/* SM8250 has no Apple SART. Accept only the known RAM tree. An unexpected
 * peripheral needs a real platform driver before this can go any further. */
void
sart_bootstrap(void)
{
    if (!translation_checked || umi26_check_early(PE_state.bootArgs) != UMI26_OK ||
        !umi26_ram_io_ok())
        __builtin_trap();
    umi26_progress(4);
}
