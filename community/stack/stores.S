// SPDX-License-Identifier: Apache-2.0
// Leaf functions. Preserve the caller's x29 in x9 and use x0 as a mock frame.
.text
.global direct
.type direct, %function
direct:
    mov x9, x29
    mov x29, x0
    stur x1, [x29, #-256]
    mov x29, x9
    ret
.size direct, .-direct

.global indirect
.type indirect, %function
indirect:
    mov x9, x29
    mov x29, x0
    sub x10, x29, #264
    str x1, [x10]
    mov x29, x9
    ret
.size indirect, .-indirect
.section .note.GNU-stack,"",%progbits
