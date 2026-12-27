// No theorem covers this file, nor what is made of it.
// link: -Wl,-segaddr,__RRO,0x101000000 -Wl,-segprot,__RRO,r,r -Wl,-segaddr,__RTEXT,0x101004000 -Wl,-segprot,__RTEXT,rx,rx -Wl,-segaddr,__RDATA,0x101008000 -Wl,-segprot,__RDATA,rw,rw
.section __RRO,__const
.globl _rat_image
_rat_image:
.byte 0
.section __RTEXT,__text,regular,pure_instructions
.p2align 2
ldr x0, [sp]
mov x8, #94
mrs x16, TPIDRRO_EL0
and x16, x16, #0xfffffffffffffff8
adrp x17, _rat_key_offset@PAGE
ldr x17, [x17, _rat_key_offset@PAGEOFF]
ldr x16, [x16, x17]
str x0, [x16]
b _rat_gate
.section __RDATA,__data
.byte 0
.section __DATA,__const
.p2align 3
.globl _rat_entry
_rat_entry:
.quad _rat_image + 16384
