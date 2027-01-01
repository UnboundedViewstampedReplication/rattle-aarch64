// SPDX-License-Identifier: Apache-2.0
// Appended to the assembly of guest.c. The offsets are those of its struct state and struct block.

// void probe(struct block *): enters the gate as a compiled program does, with every register and the
// stack pointer from block->shot->before, and records them in block->shot->after. A new thread comes
// back at the same place on its own block, and leaves by the frame that its block names.
.text
.p2align 2
.globl _probe
_probe:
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
    mrs x9, fpcr
    mrs x10, fpsr
    stp x9, x10, [sp, #160]
    mov x9, sp
    str x9, [x0, #8]
    ldr x16, [x0]
    ldr x9, [x16, #256]
    msr nzcv, x9
    ldr x9, [x16, #264]
    msr fpcr, x9
    ldr x9, [x16, #272]
    msr fpsr, x9
    add x17, x16, #288
    ldp q0, q1, [x17, #0]
    ldp q2, q3, [x17, #32]
    ldp q4, q5, [x17, #64]
    ldp q6, q7, [x17, #96]
    ldp q8, q9, [x17, #128]
    ldp q10, q11, [x17, #160]
    ldp q12, q13, [x17, #192]
    ldp q14, q15, [x17, #224]
    ldp q16, q17, [x17, #256]
    ldp q18, q19, [x17, #288]
    ldp q20, q21, [x17, #320]
    ldp q22, q23, [x17, #352]
    ldp q24, q25, [x17, #384]
    ldp q26, q27, [x17, #416]
    ldp q28, q29, [x17, #448]
    ldp q30, q31, [x17, #480]
    ldr x9, [x16, #248]
    mov sp, x9
    ldp x0, x1, [x16, #0]
    ldp x2, x3, [x16, #16]
    ldp x4, x5, [x16, #32]
    ldp x6, x7, [x16, #48]
    ldp x8, x9, [x16, #64]
    ldp x10, x11, [x16, #80]
    ldp x12, x13, [x16, #96]
    ldp x14, x15, [x16, #112]
    ldr x19, [x16, #152]
    ldp x20, x21, [x16, #160]
    ldp x22, x23, [x16, #176]
    ldp x24, x25, [x16, #192]
    ldp x26, x27, [x16, #208]
    ldp x28, x29, [x16, #224]
    ldr x30, [x16, #240]
    // The stub that compiler/cli/src/macos.rt puts for each svc.
    mrs x16, TPIDRRO_EL0
    and x16, x16, #0xfffffffffffffff8
    adrp x17, _rat_key_offset@PAGE
    ldr x17, [x17, _rat_key_offset@PAGEOFF]
    ldr x16, [x16, x17]
    str x0, [x16]
    adrp x17, L_back@PAGE
    add x17, x17, L_back@PAGEOFF
    str x17, [x16, #152]
    b _rat_gate
L_back:
    // Only x16 and x17 are free here. A block has 128 KiB and starts at a multiple of that.
    mov x16, sp
    and x16, x16, #0xfffffffffffe0000
    ldr x17, [x16]
    add x17, x17, #800
    stp x0, x1, [x17, #0]
    stp x2, x3, [x17, #16]
    stp x4, x5, [x17, #32]
    stp x6, x7, [x17, #48]
    stp x8, x9, [x17, #64]
    stp x10, x11, [x17, #80]
    stp x12, x13, [x17, #96]
    stp x14, x15, [x17, #112]
    str x19, [x17, #152]
    stp x20, x21, [x17, #160]
    stp x22, x23, [x17, #176]
    stp x24, x25, [x17, #192]
    stp x26, x27, [x17, #208]
    stp x28, x29, [x17, #224]
    str x30, [x17, #240]
    mov x0, sp
    str x0, [x17, #248]
    mrs x0, nzcv
    str x0, [x17, #256]
    mrs x0, fpcr
    str x0, [x17, #264]
    mrs x0, fpsr
    str x0, [x17, #272]
    add x17, x17, #288
    stp q0, q1, [x17, #0]
    stp q2, q3, [x17, #32]
    stp q4, q5, [x17, #64]
    stp q6, q7, [x17, #96]
    stp q8, q9, [x17, #128]
    stp q10, q11, [x17, #160]
    stp q12, q13, [x17, #192]
    stp q14, q15, [x17, #224]
    stp q16, q17, [x17, #256]
    stp q18, q19, [x17, #288]
    stp q20, q21, [x17, #320]
    stp q22, q23, [x17, #352]
    stp q24, q25, [x17, #384]
    stp q26, q27, [x17, #416]
    stp q28, q29, [x17, #448]
    stp q30, q31, [x17, #480]
    ldr x16, [x16, #8]
    mov sp, x16
    ldp x9, x10, [sp, #160]
    msr fpcr, x9
    msr fpsr, x10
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

// A copy of gate.s calls this right after each C function, before it restores anything. It records in
// guest.c's struct native what a C function has to keep. It changes x9, x10 and x30 only, which the
// gate loads again, and leaves the result in x0.
.globl _rat_seen
_rat_seen:
    adrp x9, _native@PAGE
    add x9, x9, _native@PAGEOFF
    stp x19, x20, [x9, #0]
    stp x21, x22, [x9, #16]
    stp x23, x24, [x9, #32]
    stp x25, x26, [x9, #48]
    stp x27, x28, [x9, #64]
    mov x10, sp
    stp x29, x10, [x9, #80]
    stp q8, q9, [x9, #96]
    stp q10, q11, [x9, #128]
    stp q12, q13, [x9, #160]
    stp q14, q15, [x9, #192]
    ldr x10, [x9, #224]
    add x10, x10, #1
    str x10, [x9, #224]
    ret
