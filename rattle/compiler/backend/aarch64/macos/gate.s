// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Modified for the ARM64 port to call libSystem identity functions directly.

// A system call's stub has put the thread's frame in x16, saved x0 there, and put where to go on in
// the frame. x16 and x17 are scratch at every call site (PORT.md, Registers). Linux keeps every other
// register but x0, and the flags and vector registers, so this keeps all of them around the C call.
// It writes nothing on the program's stack: a thread unmaps its stack before its last call.
.section __TEXT,__text,regular,pure_instructions
.p2align 2
.globl _rat_gate
_rat_gate:
    stp x1, x2, [x16, #8]
    stp x3, x4, [x16, #24]
    stp x5, x6, [x16, #40]
    stp x7, x8, [x16, #56]
    stp x9, x10, [x16, #72]
    stp x11, x12, [x16, #88]
    stp x13, x14, [x16, #104]
    str x15, [x16, #120]
    mrs x17, nzcv
    stp x17, x30, [x16, #128]
    mov x17, sp
    str x17, [x16, #144]
    add x17, x16, #160
    stp q0, q1, [x17, #0]
    stp q2, q3, [x17, #32]
    stp q4, q5, [x17, #64]
    stp q6, q7, [x17, #96]
    stp q8, q9, [x17, #128]
    stp q10, q11, [x17, #160]
    stp q12, q13, [x17, #192]
    stp q14, q15, [x17, #224]
    add x17, x17, #256
    stp q16, q17, [x17, #0]
    stp q18, q19, [x17, #32]
    stp q20, q21, [x17, #64]
    stp q22, q23, [x17, #96]
    stp q24, q25, [x17, #128]
    stp q26, q27, [x17, #160]
    stp q28, q29, [x17, #192]
    stp q30, q31, [x17, #224]
    // x19 to x29, which C keeps: a new thread starts with its parent's.
    add x17, x16, #688
    stp x19, x20, [x17, #0]
    stp x21, x22, [x17, #16]
    stp x23, x24, [x17, #32]
    stp x25, x26, [x17, #48]
    stp x27, x28, [x17, #64]
    str x29, [x17, #80]
    ldr x17, [x16, #672]
    mov sp, x17
    mov x19, x16
    // Identity queries have matching semantics and no errno path.
    // Use the host stack and preserve every guest register and the flags.
    cmp x8, #172
    b.eq L_pid
    cmp x8, #173
    b.eq L_ppid
    cmp x8, #174
    b.eq L_uid
    cmp x8, #175
    b.eq L_euid
    cmp x8, #176
    b.eq L_gid
    cmp x8, #177
    b.eq L_egid
    mov x0, x16
    bl _rat_linux_call
    b L_restore
L_pid:
    bl _getpid
    b L_identity
L_ppid:
    bl _getppid
    b L_identity
L_uid:
    bl _getuid
    b L_identity
L_euid:
    bl _geteuid
    b L_identity
L_gid:
    bl _getgid
    b L_identity
L_egid:
    bl _getegid
L_identity:
    // Only the low 32 bits of Apple's return value are defined here.
    mov w0, w0
    str x0, [x19]
L_restore:
    mov x16, x19
    ldr x19, [x16, #688]
    add x17, x16, #160
    ldp q0, q1, [x17, #0]
    ldp q2, q3, [x17, #32]
    ldp q4, q5, [x17, #64]
    ldp q6, q7, [x17, #96]
    ldp q8, q9, [x17, #128]
    ldp q10, q11, [x17, #160]
    ldp q12, q13, [x17, #192]
    ldp q14, q15, [x17, #224]
    add x17, x17, #256
    ldp q16, q17, [x17, #0]
    ldp q18, q19, [x17, #32]
    ldp q20, q21, [x17, #64]
    ldp q22, q23, [x17, #96]
    ldp q24, q25, [x17, #128]
    ldp q26, q27, [x17, #160]
    ldp q28, q29, [x17, #192]
    ldp q30, q31, [x17, #224]
    ldr x17, [x16, #144]
    mov sp, x17
    ldp x17, x30, [x16, #128]
    msr nzcv, x17
    ldp x0, x1, [x16, #0]
    ldp x2, x3, [x16, #16]
    ldp x4, x5, [x16, #32]
    ldp x6, x7, [x16, #48]
    ldp x8, x9, [x16, #64]
    ldp x10, x11, [x16, #80]
    ldp x12, x13, [x16, #96]
    ldp x14, x15, [x16, #112]
    ldr x17, [x16, #152]
    br x17

// void rat_resume(struct frame *): a new thread's side of clone. It gets the parent's registers,
// its vector registers, 0 in x0 and the stack that clone was given, and goes on after the call.
.globl _rat_resume
_rat_resume:
    mov x16, x0
    add x17, x16, #160
    ldp q0, q1, [x17, #0]
    ldp q2, q3, [x17, #32]
    ldp q4, q5, [x17, #64]
    ldp q6, q7, [x17, #96]
    ldp q8, q9, [x17, #128]
    ldp q10, q11, [x17, #160]
    ldp q12, q13, [x17, #192]
    ldp q14, q15, [x17, #224]
    add x17, x17, #256
    ldp q16, q17, [x17, #0]
    ldp q18, q19, [x17, #32]
    ldp q20, q21, [x17, #64]
    ldp q22, q23, [x17, #96]
    ldp q24, q25, [x17, #128]
    ldp q26, q27, [x17, #160]
    ldp q28, q29, [x17, #192]
    ldp q30, q31, [x17, #224]
    add x17, x16, #688
    ldp x19, x20, [x17, #0]
    ldp x21, x22, [x17, #16]
    ldp x23, x24, [x17, #32]
    ldp x25, x26, [x17, #48]
    ldp x27, x28, [x17, #64]
    ldr x29, [x17, #80]
    ldr x17, [x16, #144]
    mov sp, x17
    ldp x17, x30, [x16, #128]
    msr nzcv, x17
    ldp x1, x2, [x16, #8]
    ldp x3, x4, [x16, #24]
    ldp x5, x6, [x16, #40]
    ldp x7, x8, [x16, #56]
    ldp x9, x10, [x16, #72]
    ldp x11, x12, [x16, #88]
    ldp x13, x14, [x16, #104]
    ldr x15, [x16, #120]
    mov x0, #0
    ldr x17, [x16, #152]
    br x17

// void *rat_frame_here(void): what a stub will find, so that C can check it.
.globl _rat_frame_here
_rat_frame_here:
    mrs x0, TPIDRRO_EL0
    and x0, x0, #0xfffffffffffffff8
    adrp x1, _rat_key_offset@PAGE
    ldr x1, [x1, _rat_key_offset@PAGEOFF]
    ldr x0, [x0, x1]
    ret

// void rat_enter(void *sp, uint64_t entry): the state Linux starts a process in.
.globl _rat_enter
_rat_enter:
    mov sp, x0
    mov x29, #0
    mov x30, #0
    br x1
