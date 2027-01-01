// SPDX-License-Identifier: Apache-2.0
.section __TEXT,__text,regular,pure_instructions
.p2align 2
// int rat_contain(struct contained *here, void (*call)(void *), void *box): 0 once the call returns.
.globl _rat_contain
_rat_contain:
    stp x19, x20, [x0, #0]
    stp x21, x22, [x0, #16]
    stp x23, x24, [x0, #32]
    stp x25, x26, [x0, #48]
    stp x27, x28, [x0, #64]
    stp x29, x30, [x0, #80]
    mov x9, sp
    str x9, [x0, #96]
    stp d8, d9, [x0, #104]
    stp d10, d11, [x0, #120]
    stp d12, d13, [x0, #136]
    stp d14, d15, [x0, #152]
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    mov x0, x2
    blr x1
    ldp x29, x30, [sp], #16
    mov w0, #0
    ret

// Where a panic goes on, on the stack and with x0 as above: the same return, with 1.
.globl _rat_contain_land
_rat_contain_land:
    ldp x19, x20, [x0, #0]
    ldp x21, x22, [x0, #16]
    ldp x23, x24, [x0, #32]
    ldp x25, x26, [x0, #48]
    ldp x27, x28, [x0, #64]
    ldp x29, x30, [x0, #80]
    ldp d8, d9, [x0, #104]
    ldp d10, d11, [x0, #120]
    ldp d12, d13, [x0, #136]
    ldp d14, d15, [x0, #152]
    mov w0, #1
    ret
