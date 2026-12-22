// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

    .text
    .globl m_LoadAddress
    .balign 4096
m_LoadAddress:
    .globl m_LocalsAlign
    .set m_LocalsAlign, m_LoadAddress + 4096
    .globl main_fn
main_fn:
    stp x29, x30, [sp, #-16]!
    bl c_main_f
    mov x9, x0
    ldp x29, x30, [sp], #16
    ret
    .data
    .balign 8
    .globl m_PointersStart
    .globl m_PointersEnd
m_PointersStart:
m_PointersEnd:
    .quad 0
    .bss
    .balign 4096
    .globl m_LocalsStart
    .globl m_FirstLocal
    .globl m_LocalsEnd
m_LocalsStart:
m_FirstLocal:
    .skip 8192
m_LocalsEnd:
