// SPDX-License-Identifier: Apache-2.0
// The six labelled instructions come from Christopher Owen's report on #33.
// x0 points at an initial frame followed by space for one copy after each step.
#ifdef __APPLE__
#define SYMBOL(name) _##name
#else
#define SYMBOL(name) name
#endif
#define ENTRY(name) export_label SYMBOL(name)
.macro export_label label
    .globl \label
\label:
.endm

.text
.p2align 2
.macro begin_frame size
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    sub sp, sp, #\size
    mov x4, x0
    mov x5, sp
1:
    ldr x6, [x4], #8
    str x6, [x5], #8
    cmp x5, x29
    b.ne 1b
.endm

.macro snapshot
    mov x5, sp
1:
    ldr x6, [x5], #8
    str x6, [x4], #8
    cmp x5, x29
    b.ne 1b
.endm

.macro finish
    mov sp, x29
    ldp x29, x30, [sp], #16
    ret
.endm

ENTRY(probe_local)
    begin_frame 464
    mov x0, x1
    cmp x2, #23
    b.ne 2f
ENTRY(local23)
    str x0, [sp, #208]
    b 3f
2:
ENTRY(local24)
    str x0, [sp, #200]
3:
    snapshot
    finish

ENTRY(probe_parameters)
    begin_frame 272
ENTRY(direct_store)
    stur x1, [x29, #-256]
    snapshot
ENTRY(temporary_store)
    stur x2, [x29, #-40]
#ifdef TRANSIENT_CONTROL
    // Deliberately change a guard, then restore it after the second snapshot.
    ldr x7, [sp, #24]
    str xzr, [sp, #24]
#endif
    snapshot
#ifdef TRANSIENT_CONTROL
    str x7, [sp, #24]
#endif
ENTRY(temporary_load)
    ldr x3, [sp, #232]
    snapshot
ENTRY(final_store)
    str x3, [sp, #8]
    snapshot
    mov x0, x3
    finish

#ifdef __ELF__
.section .note.GNU-stack,"",%progbits
#endif
