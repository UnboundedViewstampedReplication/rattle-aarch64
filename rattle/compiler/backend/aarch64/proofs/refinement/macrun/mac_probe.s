// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
// A guest for `mac_check.py`: it writes out the launch as it finds it. `mac_check.py` puts the
// `// link:` line of a built program in front.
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

.section __RRO,__const
.globl _rat_image
_rat_image: .quad 0

.section __DATA,__const
.p2align 3
.globl _rat_entry
_rat_entry: .quad L_start

.section __RTEXT,__text,regular,pure_instructions
.p2align 2
L_start:
    adr x20, L_start           // `pc` at entry
    mov x21, sp
    adrp x22, _rat_image@PAGE
    add x22, x22, _rat_image@PAGEOFF
    // The bottom of the 64 MiB under the stack's top takes a write.
    mov x23, #0xe000
    movk x23, #0x3ff, lsl #16
    sub x23, x21, x23
    str x21, [x23]
    ldr x23, [x23]
    sub x1, x21, #32           // below `sp`, so the block stays as it was
    stp x20, x21, [x1]
    stp x22, x23, [x1, #16]
    mov x0, #1
    mov x2, #32
    guest 64
    mov x0, #1
    mov x1, x21
    mov x2, #8192              // the strings end 16 KiB under the region's end
    guest 64
    mov x0, #0
    guest 94
