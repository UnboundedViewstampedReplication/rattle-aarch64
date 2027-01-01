// SPDX-License-Identifier: Apache-2.0
// Check libSystem calls and the flags, integer and vector register contract.
.macro guest
    mov x8, #$0
    mrs x16, TPIDRRO_EL0
    and x16, x16, #0xfffffffffffffff8
    adrp x17, _rat_key_offset@PAGE
    ldr x17, [x17, _rat_key_offset@PAGEOFF]
    ldr x16, [x16, x17]
    str x0, [x16]
    adr x17, 1f
    str x17, [x16, #152]
    b _rat_gate
1:
.endm

.macro query
    cmp x1, x1
    guest $0
    b.ne L_fail
    cmp x1, #19
    b.ne L_fail
    cmp x8, #$0
    b.ne L_fail
    fmov x2, d0
    cmp x2, #19
    b.ne L_fail
    str x0, [sp, #$1]
.endm

.data
.p2align 3
.globl _rat_entry
_rat_entry: .quad L_start
.text
.p2align 2
L_start:
    sub sp, sp, #48
    mov x1, #19
    fmov d0, x1
    query 172, 0
    query 173, 8
    query 174, 16
    query 175, 24
    query 176, 32
    query 177, 40
    mov x0, #1
    mov x1, sp
    mov x2, #48
    guest 64
    cmp x0, #48
    cset w0, ne
    guest 94
L_fail:
    mov x0, #1
    guest 94
