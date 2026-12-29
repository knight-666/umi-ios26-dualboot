/* Stackless code inserted inside the copied program. All branches are
 * page-local. Keep an identity view for vectors and both SCTLR transitions.
 * x19..x22 preserve CPU 7's initial control registers until CPU_OFF. */
#ifndef UMI26_M10_CODE_H
#define UMI26_M10_CODE_H
#define M10_ENTER \
    "30: mrs x19, sctlr_el1\n" \
    "mrs x20, tcr_el1\nmrs x21, ttbr0_el1\nmrs x22, mair_el1\n" \
    "mrs x23, id_aa64mmfr0_el1\n" \
    "ubfx x24, x23, #20, #4\nsub x24, x24, #1\ncmp x24, #1\nb.hi 40f\n" \
    "and x23, x23, #15\ncbz x23, 40f\n" \
    "adr x23, 35f\nmsr vbar_el1, x23\nisb\n" \
    "mov x23, #0x44\nmsr mair_el1, x23\n" \
    "mov x23, #0x100000000\nmovk x23, #0x4000, lsl #16\nmovk x23, #0x4000\n" \
    "msr ttbr0_el1, x23\n" \
    "mov x23, #0x100000000\nmovk x23, #0x409c, lsl #16\nmovk x23, #0xb01c\n" \
    "msr tcr_el1, x23\nisb\ndsb sy\ntlbi vmalle1\ndsb sy\nisb\n" \
    "bic x23, x19, #4\nbic x23, x23, #0x1000\norr x23, x23, #1\n" \
    "msr sctlr_el1, x23\nisb\n" \
    "mrs x23, sctlr_el1\ntbz x23, #0, 9f\n" \
    "adr x23, 4f\nadd x23, x23, #4, lsl #12\nbr x23\n" \
    "4: adr x13, 30b\n"

/* Sample the actual execution view and translation at every heartbeat. */
#define M10_SAMPLE \
    "adr x13, 30b\nstr x13, [x9, #136]\n" \
    "mrs x23, sctlr_el1\nstr x23, [x9, #184]\n" \
    "mrs x23, tcr_el1\nstr x23, [x9, #192]\n" \
    "mrs x23, ttbr0_el1\nstr x23, [x9, #200]\n" \
    "at s1e1r, x13\nisb\nmrs x23, par_el1\nstr x23, [x9, #208]\n"

/* Bit 14 distinguishes the alias from the aligned physical code page.
 * No success token on exceptions, expired waits or rejected inputs. */
#define M10_LEAVE \
    "mov x25, x0\nb 32f\n" \
    "9: mov x25, xzr\n" \
    "32: adr x23, 33f\nbic x23, x23, #0x4000\nbr x23\n" \
    "33: dsb sy\nmsr sctlr_el1, x19\nisb\n" \
    "tlbi vmalle1\ndsb sy\nisb\n" \
    "msr tcr_el1, x20\nmsr ttbr0_el1, x21\nmsr mair_el1, x22\nisb\n" \
    "mov x9, #0x100000000\nmovk x9, #0x4000, lsl #16\n" \
    "cbz x25, 34f\n" \
    "mrs x23, sctlr_el1\nstr x23, [x9, #216]\n" \
    "adr x23, 30b\nstr x23, [x9, #224]\nstr x19, [x9, #232]\n" \
    "dsb sy\nstr x25, [x9, #176]\ndsb sy\nsev\nb 40f\n" \
    "34: mov x23, #1\nstr x23, [x9, #240]\ndsb sy\n" \
    "40: mov x0, #2\nmovk x0, #0x8400, lsl #16\n"

#define M10_VECTORS ".balign 2048\n35:\n.rept 16\nb 9b\n.balign 128\n.endr\n"
#endif
