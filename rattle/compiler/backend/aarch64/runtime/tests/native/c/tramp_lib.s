// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

    .text
    .globl call_lib
call_lib:
    stp x29, x30, [sp, #-96]!
    stp x19, x20, [sp, #16]
    stp x21, x22, [sp, #32]
    stp x27, x28, [sp, #48]
    mov x16, x0
    blr x16
    ldp x27, x28, [sp, #48]
    ldp x21, x22, [sp, #32]
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #96
    ret
