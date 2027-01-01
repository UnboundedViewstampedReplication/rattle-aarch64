// SPDX-License-Identifier: Apache-2.0
// Capture Linux's entry state, restore x0..x1 and sp, then enter static libc.
.text
.globl capture
.type capture, %function
capture:
    stp x0, x1, [sp, #-16]!
    adrp x0, entry_state
    add x0, x0, :lo12:entry_state
    stp x2, x3, [x0, #16]
    stp x4, x5, [x0, #32]
    stp x6, x7, [x0, #48]
    stp x8, x9, [x0, #64]
    stp x10, x11, [x0, #80]
    stp x12, x13, [x0, #96]
    stp x14, x15, [x0, #112]
    stp x16, x17, [x0, #128]
    stp x18, x19, [x0, #144]
    stp x20, x21, [x0, #160]
    stp x22, x23, [x0, #176]
    stp x24, x25, [x0, #192]
    stp x26, x27, [x0, #208]
    stp x28, x29, [x0, #224]
    add x1, sp, #16
    stp x30, x1, [x0, #240]
    mov x2, x0
    ldp x0, x1, [sp], #16
    stp x0, x1, [x2]
    ldr x2, [x2, #16]
    b _start
.size capture, .-capture
.section .note.GNU-stack,"",%progbits
