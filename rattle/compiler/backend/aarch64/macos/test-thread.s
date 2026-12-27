// SPDX-License-Identifier: Apache-2.0
// Exercise the same gate as the compiler. Child publishes 42 and wakes its
// parent. The expected-value check closes the race with a late first wait.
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
.data
.p2align 3
.globl _rat_entry
_rat_entry: .quad L_start
L_state: .long 0
.p2align 4
.space 32768
L_top:
.text
.p2align 2
L_start:
    adrp x20, L_state@PAGE
    add x20, x20, L_state@PAGEOFF
    adrp x1, L_top@PAGE
    add x1, x1, L_top@PAGEOFF
    mov x0, #0xf00
    movk x0, #5, lsl #16
    guest 220
    cbz x0, L_child
    tbnz x0, #63, L_fail
L_wait:
    ldar w4, [x20]
    cbnz w4, L_done
    mov x0, x20
    mov x1, #128
    mov x2, #0
    mov x3, #0
    guest 98
    cbz x0, L_wait
    cmn x0, #11
    b.eq L_wait
L_fail:
    mov x0, #1
    guest 94
L_done:
    cmp w4, #42
    cset w0, ne
    guest 94
L_child:
    mov w4, #42
    stlr w4, [x20]
    mov x0, x20
    mov x1, #129
    mov x2, #1
    guest 98
    mov x0, #0
    guest 93
