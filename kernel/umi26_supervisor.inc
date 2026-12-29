/* Standalone QEMU virt CPU 0. Not part of the EFI or kernel link.
 * No MMU. Only the optional reporting build uses a stack and PL011.
 * x19 points to the host-supplied addresses. x20-x27 survive HVC. */
.text
primary:
    msr daifset, #15
#ifdef UMI26_QEMU_PROGRESS
    adr x9, primary
    add sp, x9, #16, lsl #12
#endif
    mov x25, #0
    mov x26, #0
    mov x27, #0
    adr x19, config
    mrs x1, CurrentEL
    cmp x1, #4
    b.ne bad_cpu
    mrs x1, MPIDR_EL1
    ubfx x1, x1, #0, #24
    cbnz x1, bad_cpu
    mrs x20, CNTFRQ_EL0
    ldr x1, [x19, #40]
    cmp x20, x1
    b.ne bad_cpu
    bl affinity
    cmp w0, #1
    b.ne bad_initial
    ldp x2, x3, [x19]
    ldp x22, x23, [x19, #16]
    ldr x24, [x19, #32]
    dsb sy
    mrs x21, CNTVCT_EL0
    mov x0, #3
    movk x0, #0xc400, lsl #16
    mov x1, #7
    hvc #0
    cbnz w0, bad_start
poll:
    bl affinity
    cmp w0, #2
    b.hi bad_state
    dmb sy
    ldr x1, [x22]
    cmp x1, #1
    b.hi bad_record
    ldr x2, [x23, #8]
    cmp x2, #4
    b.hi bad_record
    cmp x2, x25
    b.lo bad_record
    mov x25, x2
    orr x26, x26, x1
    /* CPU_ON queues work. An OFF sample before the first acknowledgement
     * may still be the initial state. Never count that sample as exit. */
    cbnz w0, pending
    mov x27, #1
pending:
    cbz x26, wait_more
    cmp w0, #1
    b.eq check_off
wait_more:
#ifdef UMI26_QEMU_PROGRESS
    mov x0, #7
    bl tick
#endif
    isb
    mrs x3, CNTVCT_EL0
    sub x3, x3, x21
    cmp x3, x20
    b.lo poll
    mov x0, #6
    b done
affinity:
    mov x0, #4
    movk x0, #0xc400, lsl #16
    mov x1, #7
    mov x2, #0
    hvc #0
    ret
check_off:
    bl affinity
    cmp w0, #1
    b.ne wait_more
    dmb sy
    ldr x1, [x22]
    ldr x25, [x23, #8]
    cmp x1, #1
    b.ne bad_record
    cmp x25, #4
    b.ne bad_record
    ldr w3, [x23, #128]
    cmp w3, #64
    b.ne bad_record
    ldr x3, [x24]
    cmp x3, #7
    b.ne bad_record
    mov x0, #0
    b done
bad_cpu:
    mov x0, #1
    b done
bad_initial:
    mov x0, #2
    b done
bad_start:
    mov x0, #3
    b done
bad_state:
    mov x0, #4
    b done
bad_record:
    mov x0, #5
    b done
.org 0x200
done:
#ifdef UMI26_QEMU_PROGRESS
    mov x28, x0
    b reply
#else
    b done
#endif
.org 0x210
silent_cpu:
    wfe
    b silent_cpu
.org 0x240
config:
    .space 48
#ifdef UMI26_QEMU_PROGRESS
reply:
    mov x0, x28
    bl tick
    b reply
tick:
    mov x1, x25
    mov x2, x26
    mov x3, x27
    b umi26_qemu_tick
#endif
