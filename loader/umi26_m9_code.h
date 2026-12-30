/* Linked into the EFI image. Only the closed, position-independent fragment
 * [m9_program, m9_program_end) is copied into the separate code page.
 * x0 carries a per-run token, never an address or an executable command. */
#ifndef UMI26_M9_CODE_H
#define UMI26_M9_CODE_H
#ifdef UMI26_M9_VIRT
#define M9_CALL "hvc #0\n"
#else
#define M9_CALL "smc #0\n"
#endif
#ifdef UMI26_HANDOFF
#include "umi26_m11_code.h"
#elif defined(UMI26_MMU_TEST)
#include "umi26_m10_code.h"
#endif
extern void m9_entry(void), m9_stub_end(void);
extern const uint8_t m9_program[], m9_program_end[];
__asm__(".text\n"
        ".balign 2048\n"
        ".globl m9_entry\nm9_entry:\n"
        "msr daifset, #15\n"
        "adr x11, 2f\n"
        "msr vbar_el1, x11\n"
        "isb\n"
        "mrs x11, CurrentEL\n"
        "cmp x11, #4\n"
        "b.ne 1f\n"
        "mrs x11, sctlr_el1\n"
        "tbnz x11, #0, 1f\n"
        "mrs x11, mpidr_el1\n"
        "ubfx x12, x11, #32, #8\n"
        "cbnz x12, 1f\n"
        "ubfx x11, x11, #0, #24\n"
#ifdef UMI26_M9_VIRT
        "cmp x11, #7\n"
#else
        "cmp x11, #0x700\n"
#endif
        "b.ne 1f\n"
        "cbz x0, 1f\n"
        "ic iallu\n"
        "dsb sy\nisb\n"
        "mov x9, #0x100000000\n"
        "movk x9, #0x300, lsl #16\n"
#ifdef UMI26_HANDOFF
        "mov x28, x0\n"
        M11_BOOT_PA
#endif
        "br x9\n"
        /* Local exception landing. Never resume an unexpected instruction. */
        "1: mov x0, #2\nmovk x0, #0x8400, lsl #16\n"
        "mov x1, xzr\nmov x2, xzr\nmov x3, xzr\n"
        M9_CALL
        "3: wfe\nb 3b\n"
        ".balign 2048\n"
        "2:\n.rept 16\nb 1b\n.balign 128\n.endr\n"
        ".globl m9_stub_end\nm9_stub_end:\n"

        ".balign 128\n"
        ".globl m9_program\nm9_program:\n"
#ifdef UMI26_HANDOFF
        M11_ENTER
#else
#ifdef UMI26_MMU_TEST
        M10_ENTER
#else
        "4: adr x13, 4b\n"
#endif
        "mov x9, #0x100000000\n"
        "movk x9, #0x4000, lsl #16\n"
#endif
        "ldr x10, [x9]\n"
        "cmp x10, x0\nb.ne 9f\n"
        "mrs x10, mpidr_el1\nstr x10, [x9, #144]\n"
        "mrs x10, CurrentEL\nstr x10, [x9, #152]\n"
        "str x13, [x9, #136]\n"
        "str x0, [x9, #160]\n"
        "mrs x10, cntfrq_el0\n"
        "mov x11, #10\nudiv x12, x10, x11\n"
        "mov x14, #0\n"
        /* Use the secondary's own timer and bound the wait even if it stops. */
        "5: isb\nmrs x15, cntvct_el0\n"
        "mov x16, #0x40000000\n"
        "6: isb\nmrs x17, cntvct_el0\n"
        "sub x11, x17, x15\ncmp x11, x12\nb.hs 7f\n"
        "subs x16, x16, #1\nb.ne 6b\nb 9f\n"
        "7: add x14, x14, #1\n"
#ifdef UMI26_HANDOFF
        M11_SAMPLE
#elif defined(UMI26_MMU_TEST)
        M10_SAMPLE
#endif
        "str x17, [x9, #168]\n"
        "dsb sy\nstr x14, [x9, #128]\ndsb sy\nsev\n"
#ifdef UMI26_HANDOFF
        M11_PUBLISH
#endif
        "mov x16, #0x1000000\n"
        "8: ldr x11, [x9, #8]\ncmp x11, x14\nb.eq 10f\n"
        "subs x16, x16, #1\nb.ne 8b\nb 9f\n"
        "10: dmb sy\ncmp x14, #5\nb.lo 5b\n"
#ifdef UMI26_HANDOFF
        M11_LEAVE
#elif defined(UMI26_MMU_TEST)
        M10_LEAVE
#else
        "str x0, [x9, #176]\ndsb sy\nsev\n"
        "9: mov x0, #2\nmovk x0, #0x8400, lsl #16\n"
#endif
        "mov x1, xzr\nmov x2, xzr\nmov x3, xzr\n"
        M9_CALL
        "11: wfe\nb 11b\n"
#ifdef UMI26_HANDOFF
        M11_VECTORS
#elif defined(UMI26_MMU_TEST)
        M10_VECTORS
#endif
        ".globl m9_program_end\nm9_program_end:\n");
#undef M9_CALL
#endif
