// Hand-written protocol fixture, not compiler output.
// link: -Wl,-segaddr,__RRO,0x101000000 -Wl,-segprot,__RRO,r,r -Wl,-segaddr,__RTEXT,0x101004000 -Wl,-segprot,__RTEXT,rx,rx -Wl,-segaddr,__RDATA,0x101008000 -Wl,-segprot,__RDATA,rw,rw
// SPDX-License-Identifier: Apache-2.0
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
_rat_image: .byte 0
.section __RTEXT,__text,regular,pure_instructions
.p2align 2
    sub sp, sp, #16
    mov x20, #1
L_next:
    mov x0, #0
    add x1, sp, #8
    mov x2, #8
    guest 63
    cmp x0, #8
    b.ne L_failed
    str x20, [sp]
    ldr x4, [sp, #8]
    mov x5, #2
    sub x5, x5, x20
    add x4, x4, x5
    str x4, [sp, #8]
    mov x0, #1
    mov x1, sp
    mov x2, #16
    guest 64
    cmp x0, #16
    b.ne L_failed
    subs x20, x20, #1
    b.eq L_next
    mov x0, #0
    guest 94
L_failed:
    mov x0, #1
    guest 94
.section __RDATA,__data
.byte 0
.section __DATA,__const
.p2align 3
.globl _rat_entry
_rat_entry: .quad _rat_image + 16384
