// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

    .globl m_LoadAddress
    .globl m_LocalsAlign
    .set m_LoadAddress, 0x400000
    .set m_LocalsAlign, 0x401000
    .text
    .balign 16
    .globl main_fn
main_fn:
    // Called by rt_start. Keeps what it leaves in the registers for the test to see.
    adrp x1, saved_regs
    add x1, x1, :lo12:saved_regs
    str x27, [x1]
    str x28, [x1, #8]
    str x29, [x1, #16]
    str x19, [x1, #24]
    stp x29, x30, [sp, #-16]!
    bl c_main
    mov x9, x0
    ldp x29, x30, [sp], #16
    ret

    .balign 8
    .quad thread_entry
    .globl thread_desc
thread_desc:
    .quad 0

    .balign 16
thread_entry:
    // x0 = argument, x6 = descriptor, x28 = distance to this thread's locals, x27 = stack limit.
    stp x29, x30, [sp, #-16]!
    mov x2, x28
    mov x3, x27
    adrp x1, m_FirstLocal
    add x1, x1, :lo12:m_FirstLocal
    add x1, x1, x28
    bl c_thread
    ldp x29, x30, [sp], #16
    ret

    .data
    .balign 8
    .globl m_PointersStart
    .globl m_PointersEnd
m_PointersStart:
    .quad pointer_slot - 0x400000
    .quad 0
    .quad pointer_target - 0x400000
m_PointersEnd:
    .globl pointer_slot
pointer_slot:
    .quad 0
    .globl pointer_target
pointer_target:
    .quad 0x1234
    .globl saved_regs
saved_regs:
    .skip 64
    .bss
    .balign 4096
    .globl m_LocalsStart
    .globl m_FirstLocal
    .globl m_LocalsEnd
m_LocalsStart:
m_FirstLocal:
    .skip 8192
m_LocalsEnd:
