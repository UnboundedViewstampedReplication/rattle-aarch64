// SPDX-License-Identifier: Apache-2.0
// Hand-written guest for the macOS-only spawn and wait extensions.
// /bin/test a = b must return 1, and waiting twice must fail with ECHILD.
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
L_argv: .quad L_test, L_a, L_equal, L_b, 0
L_test: .asciz "/bin/test"
L_a: .asciz "a"
L_equal: .asciz "="
L_b: .asciz "b"

.text
.p2align 2
L_start:
    adrp x1, L_argv@PAGE
    add x1, x1, L_argv@PAGEOFF
    ldr x0, [x1]
    guest 0xf001
    cmp x0, #0
    b.le L_fail
    mov x19, x0
    guest 0xf002
    cmp x0, #1
    b.ne L_fail
    mov x0, x19
    guest 0xf002
    cmn x0, #10
    cset w0, ne
    guest 94
L_fail:
    mov x0, #1
    guest 94
