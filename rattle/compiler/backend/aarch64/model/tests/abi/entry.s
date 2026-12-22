// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
//
// entry.s: the registers of a program at its first instruction, written to standard output as words:
// x0 to x30, sp, nzcv, tpidr_el0, fpcr, fpsr, then v0 to v31 in 16 bytes each, then argc.
.text
.globl _start
_start:
    stp  x28, x29, [sp, #-16]!
    adrp x28, buffer
    add  x28, x28, :lo12:buffer
    // x0 to x27 first, so that x28 and x29 can be used as bases (the address is put back last)
    stp  x0,  x1,  [x28, #0]
    stp  x2,  x3,  [x28, #16]
    stp  x4,  x5,  [x28, #32]
    stp  x6,  x7,  [x28, #48]
    stp  x8,  x9,  [x28, #64]
    stp  x10, x11, [x28, #80]
    stp  x12, x13, [x28, #96]
    stp  x14, x15, [x28, #112]
    stp  x16, x17, [x28, #128]
    stp  x18, x19, [x28, #144]
    stp  x20, x21, [x28, #160]
    stp  x22, x23, [x28, #176]
    stp  x24, x25, [x28, #192]
    stp  x26, x27, [x28, #208]
    // x28 and x29 were saved on the stack, which is moved back.
    ldp  x1, x2, [sp]
    str  x1, [x28, #224]
    str  x2, [x28, #232]
    str  x30, [x28, #240]
    add  x1, sp, #16
    str  x1,  [x28, #248]
    mrs  x1, nzcv
    str  x1,  [x28, #256]
    mrs  x1, tpidr_el0
    str  x1,  [x28, #264]
    mrs  x1, fpcr
    str  x1,  [x28, #272]
    mrs  x1, fpsr
    str  x1,  [x28, #280]
    add  x2, x28, #288
    stp  q0,  q1,  [x2, #0]
    stp  q2,  q3,  [x2, #32]
    stp  q4,  q5,  [x2, #64]
    stp  q6,  q7,  [x2, #96]
    stp  q8,  q9,  [x2, #128]
    stp  q10, q11, [x2, #160]
    stp  q12, q13, [x2, #192]
    stp  q14, q15, [x2, #224]
    stp  q16, q17, [x2, #256]
    stp  q18, q19, [x2, #288]
    stp  q20, q21, [x2, #320]
    stp  q22, q23, [x2, #352]
    stp  q24, q25, [x2, #384]
    stp  q26, q27, [x2, #416]
    stp  q28, q29, [x2, #448]
    stp  q30, q31, [x2, #480]
    ldr  x1, [sp, #16]
    str  x1, [x28, #800]
    // write (1, buffer, 808)
    mov  x0, #1
    mov  x1, x28
    mov  x2, #808
    mov  x8, #64
    svc  #0
    mov  x0, #0
    mov  x8, #93
    svc  #0
.bss
.balign 16
buffer: .skip 1024
