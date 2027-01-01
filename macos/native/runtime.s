// SPDX-License-Identifier: Apache-2.0
// Runtime for rattle-native. Only the guest-relative entry changes at user link time.
.section __TEXT,__text,regular,pure_instructions
.p2align 2
L_launch:
    adrp x16, L_image@PAGE
    add x16, x16, L_image@PAGEOFF
    adrp x17, L_info@PAGE
    ldr x17, [x17, L_info@PAGEOFF]
    add x1, x16, x17
    br x1

.section __TEXT,__rmeta
.p2align 3
L_info:
    .quad 0
    .long _rat_gate - L_info
    .long _rat_key_offset - L_info

.section __DATA,__const
.p2align 3
.globl _rat_entry
_rat_entry:
    .quad L_launch

.section __RRO,__const
L_image:
    .byte 0
.section __RTEXT,__text,regular,pure_instructions
.long 0
.section __RDATA,__data
.byte 0
.zerofill __RDATA,__bss,L_bss,16384,12
