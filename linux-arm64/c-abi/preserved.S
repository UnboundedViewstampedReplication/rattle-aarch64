// AAPCS64 keeps x19 to x28 and the low halves of v8 to v15 across a call.
    .text
    .global preserved
    .type preserved, %function
preserved:                      // (call, seed, result) -> number of changed registers
    stp x29, x30, [sp, #-176]!
    stp x19, x20, [sp, #16]
    stp x21, x22, [sp, #32]
    stp x23, x24, [sp, #48]
    stp x25, x26, [sp, #64]
    stp x27, x28, [sp, #80]
    stp d8, d9, [sp, #96]
    stp d10, d11, [sp, #112]
    stp d12, d13, [sp, #128]
    stp d14, d15, [sp, #144]
    str x2, [sp, #160]
    .irp n,19,20,21,22,23,24,25,26,27,28
    mov x\n, #(0x1100 + \n)
    .endr
    .irp n,8,9,10,11,12,13,14,15
    mov x9, #(0x2200 + \n)
    fmov d\n, x9
    .endr
    mov x9, x0
    mov x0, x1
    blr x9
    ldr x2, [sp, #160]
    str x0, [x2]
    mov x0, #0
    .irp n,19,20,21,22,23,24,25,26,27,28
    mov x9, #(0x1100 + \n)
    cmp x\n, x9
    cinc x0, x0, ne
    .endr
    .irp n,8,9,10,11,12,13,14,15
    mov x9, #(0x2200 + \n)
    fmov x10, d\n
    cmp x10, x9
    cinc x0, x0, ne
    .endr
    ldp d14, d15, [sp, #144]
    ldp d12, d13, [sp, #128]
    ldp d10, d11, [sp, #112]
    ldp d8, d9, [sp, #96]
    ldp x27, x28, [sp, #80]
    ldp x25, x26, [sp, #64]
    ldp x23, x24, [sp, #48]
    ldp x21, x22, [sp, #32]
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #176
    ret
    .size preserved, . - preserved

    .global clobbers            // breaks the convention, for the control
    .type clobbers, %function
clobbers:
    mov x19, xzr
    fmov d8, xzr
    ret
    .size clobbers, . - clobbers
    .section .note.GNU-stack,"",%progbits
