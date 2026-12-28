// SPDX-License-Identifier: Apache-2.0
// The first instructions of the program, at LC_MAIN's entry: the registers go to memory before
// anything else runs. x9 and x10 are used for that and are not recorded.
.text
.p2align 2
.globl _probe_entry
_probe_entry:
    adrp x9, _entry_registers@PAGE
    add x9, x9, _entry_registers@PAGEOFF
    stp x0, x1, [x9]
    stp x2, x3, [x9, #16]
    mov x10, sp
    stp x10, x29, [x9, #32]
    adr x10, _probe_entry
    stp x30, x10, [x9, #48]
    b _report
