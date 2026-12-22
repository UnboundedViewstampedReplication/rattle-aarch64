// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

    .text
    .globl call_rt
    .type call_rt, %function
call_rt:
    stp x29, x30, [sp, #-16]!
    mov x16, x0
    mov x0, x1
    mov x1, x2
    mov x2, x3
    mov x3, x4
    mov x4, x5
    mov x5, x6
    blr x16
    mov x0, x9
    ldp x29, x30, [sp], #16
    ret
