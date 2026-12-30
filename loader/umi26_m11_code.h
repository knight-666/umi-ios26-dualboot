/* Stackless CPU 7 test. Preserve the original EL1 state in x19..22 and
 * x25. x28 holds the challenge, x24 and x26 the verified upper addresses.
 * No code or destination comes from USB or from the fixture. */
#ifndef UMI26_M11_CODE_H
#define UMI26_M11_CODE_H
#ifdef UMI26_M9_VIRT
#define M11_PSCI "mov w5, #0x7668\nmovk w5, #0x63, lsl #16\n"
#define M11_CPU "cmp w4, #7\n"
#else
#define M11_PSCI "mov w5, #0x6d73\nmovk w5, #0x63, lsl #16\n"
#define M11_CPU "cmp w4, #0x700\n"
#endif
#define M11_BOOT_PA "mov x0, #0x100000000\nmovk x0, #0x4005, lsl #16\n"
#define M11_BOX_VA "mov x9, #0xfffffff000000000\nmovk x9, #0x4400, lsl #16\n"

#define M11_ENTER \
    "30: mrs x19, sctlr_el1\nmrs x20, tcr_el1\nmrs x21, ttbr0_el1\n" \
    "mrs x22, mair_el1\nmrs x25, ttbr1_el1\nmov x27, xzr\n" \
    "mrs x23, id_aa64mmfr0_el1\nubfx x24, x23, #20, #4\n" \
    "sub x24, x24, #1\ncmp x24, #1\nb.hi 40f\nand x23, x23, #15\ncbz x23, 40f\n" \
    "adr x23, 35f\nmsr vbar_el1, x23\nisb\n" \
    "mov x23, #0xff\nmsr mair_el1, x23\n" \
    "mov x23, #0x100000000\nmovk x23, #0x4000, lsl #16\nmovk x23, #0x4000\n" \
    "msr ttbr0_el1, x23\nadd x23, x23, #4, lsl #12\nmsr ttbr1_el1, x23\n" \
    "mov x23, #0x100000000\nmovk x23, #0x7519, lsl #16\nmovk x23, #0xb519\n" \
    "msr tcr_el1, x23\nisb\ndsb sy\ntlbi vmalle1\ndsb sy\nisb\n" \
    "orr x23, x19, #1\norr x23, x23, #4\norr x23, x23, #0x1000\n" \
    "msr sctlr_el1, x23\nisb\nmrs x23, sctlr_el1\ntbz x23, #0, 9f\n" \
    "mov x4, #0x100000000\nmovk x4, #0x4005, lsl #16\ncmp x0, x4\nb.ne 9f\n" \
    "mov x5, #0xfffffff000000000\nmovk x5, #0x400, lsl #16\n" \
    "mov x6, #0x100000000\nsub x4, x5, x6\nadd x0, x0, x4\n" \
    "adr x23, 4f\nadd x23, x23, x4\nbr x23\n" \
    "4: adr x13, 30b\nmov x24, x0\n" \
    "ldr w4, [x24]\nmov w7, #2\nmovk w7, #2, lsl #16\ncmp w4, w7\nb.ne 9f\n" \
    "ldp x7, x8, [x24, #8]\ncmp x7, x5\nb.ne 9f\ncmp x8, x6\nb.ne 9f\n" \
    "mov x5, #0x7ff00000\nldr x4, [x24, #24]\ncmp x4, x5\nb.ne 9f\n" \
    "ldr x4, [x24, #1144]\ncmp x4, x5\nb.ne 9f\n" \
    "ldr x4, [x24, #32]\nmov x5, #0x100000000\nmovk x5, #0x4005, lsl #16\n" \
    "add x5, x5, #4, lsl #12\ncmp x4, x5\nb.ne 9f\n" \
    "ldr w4, [x24, #104]\ncmp w4, #952\nb.ne 9f\n" \
    "ldr w4, [x24, #108]\nmov w5, #0x6f62\nmovk w5, #0x746f, lsl #16\ncmp w4, w5\nb.ne 9f\n" \
    "ldr w4, [x24, #112]\nmov w5, #0x7063\nmovk w5, #0x3d75, lsl #16\ncmp w4, w5\nb.ne 9f\n" \
    "ldr w4, [x24, #116]\nmov w5, #0x2037\nmovk w5, #0x7063, lsl #16\ncmp w4, w5\nb.ne 9f\n" \
    "ldr w4, [x24, #120]\nmov w5, #0x7375\nmovk w5, #0x313d, lsl #16\ncmp w4, w5\nb.ne 9f\n" \
    "ldrb w4, [x24, #124]\ncbnz w4, 9f\n" \
    "ldr x26, [x24, #96]\nsub x5, x24, #16, lsl #12\ncmp x26, x5\nb.ne 9f\n" \
    "ldp w4, w5, [x26]\ncmp w4, #1\nb.ne 9f\ncmp w5, #3\nb.ne 9f\n" \
    "ldr w4, [x26, #56]\ncmp w4, #7\nb.ne 9f\n" \
    "ldr w4, [x26, #188]\nmov w5, #0x6d75\nmovk w5, #0x69, lsl #16\ncmp w4, w5\nb.ne 9f\n" \
    "ldr w4, [x26, #228]\ncmp w4, w5\nb.ne 9f\n" \
    "ldr w4, [x26, #268]\n" M11_PSCI "cmp w4, w5\nb.ne 9f\n" \
    "ldr x4, [x26, #352]\nmov x5, #0x80000000\ncmp x4, x5\nb.ne 9f\n" \
    "ldr w4, [x26, #500]\n" M11_CPU "b.ne 9f\n" \
    "ldr x0, [x26, #144]\ncmp x0, x28\nb.ne 9f\n" M11_BOX_VA

#define M11_SAMPLE \
    "adr x13, 30b\nstr x13, [x9, #136]\n" \
    "mrs x23, sctlr_el1\nstr x23, [x9, #184]\n" \
    "mrs x23, tcr_el1\nstr x23, [x9, #192]\n" \
    "mrs x23, ttbr1_el1\nstr x23, [x9, #200]\n" \
    "at s1e1r, x13\nisb\nmrs x23, par_el1\nstr x23, [x9, #208]\n" \
    "stp x24, x26, [x9, #216]\nmrs x23, ttbr0_el1\nstr x23, [x9, #232]\n" \
    "mrs x23, mair_el1\nstr x23, [x9, #248]\n"

/* Clean only CPU 7's half. Never discard the other writer's dirty lines. */
#define M11_PUBLISH \
    "add x4, x9, #128\nadd x5, x9, #256\n" \
    "37: dc cvac, x4\nadd x4, x4, #16\ncmp x4, x5\nb.lo 37b\ndsb sy\n"

/* Arm the one expected synchronous exception only after five ACKs. A real
 * exception always enters on the identity vectors. Never retry the load. */
#define M11_LEAVE \
    "add x4, x26, #4, lsl #12\nmov x27, x28\nb 38f\n" \
    "9: mov x27, xzr\nadr x23, 33f\nand x23, x23, #0x3fff\n" \
    "mov x4, #0x100000000\nmovk x4, #0x300, lsl #16\nadd x23, x23, x4\nbr x23\n" \
    "36: mrs x1, elr_el1\nmrs x2, far_el1\nmrs x3, esr_el1\n" \
    "33: dsb sy\nmsr sctlr_el1, x19\nisb\ntlbi vmalle1\ndsb sy\nisb\n" \
    "msr tcr_el1, x20\nmsr ttbr0_el1, x21\nmsr ttbr1_el1, x25\nmsr mair_el1, x22\nisb\n" \
    "mov x9, #0x100000000\nmovk x9, #0x4000, lsl #16\n" \
    "cbz x27, 34f\nstp x1, x2, [x9, #136]\nstr x3, [x9, #152]\n" \
    "mrs x23, sctlr_el1\nstr x23, [x9, #216]\n" \
    "adr x23, 30b\nstr x23, [x9, #224]\nstr x19, [x9, #232]\n" \
    "dsb sy\nstr x27, [x9, #176]\ndsb sy\nsev\nb 40f\n" \
    "34: mov x23, #1\nstr x23, [x9, #240]\ndsb sy\n" \
    "40: mov x0, #2\nmovk x0, #0x8400, lsl #16\n"

#define M11_VECTORS \
    ".balign 2048\n38: ldr x5, [x4]\nb 9b\n" \
    ".balign 2048\n35:\n.rept 16\nb 36b\n.balign 128\n.endr\n"
#endif
