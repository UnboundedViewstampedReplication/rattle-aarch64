// SPDX-License-Identifier: Apache-2.0
// Not a program of Rattle's. It uses the reserved register, to show what macOS does with it: it sets X18,
// sleeps, and counts how often the value is gone. The scan for X18 has to find each instruction marked `uses`.
.text
.p2align 2
.globl _main
_main:
    stp x29, x30, [sp, #-48]!
    mov x29, sp
    stp x19, x20, [sp, #16]
    mov w19, #0
    mov w20, #200
L_round:
    mov x18, #0x5a5a                    // uses
    mov w0, #100
    bl _usleep
    mov x9, #0x5a5a
    cmp x18, x9                         // uses
    cinc w19, w19, ne
    subs w20, w20, #1
    b.ne L_round
    adrp x0, L_format@PAGE
    add x0, x0, L_format@PAGEOFF
    sub sp, sp, #16
    str x19, [sp]
    bl _printf
    add sp, sp, #16
    mov w0, #0
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #48
    ret
_x18:
// From here on nothing runs. X18 in each place that an instruction has for a register.
    ldr x0, [x18]                       // uses
    str w18, [x0]                       // uses
    stp x0, x18, [x1]                   // uses
    ldr x0, [x1, w18, uxtw]             // uses
    madd x0, x1, x2, x18                // uses
    cbz w18, _x18                       // uses
    blr x18                             // uses
    fmov d0, x18                        // uses
    mrs x18, nzcv                       // uses
    ldadd w18, w0, [x1]                 // uses
// Near misses.
    fmov d18, x0
    mov v18.16b, v0.16b
    ldr q18, [x0, #0x180]
    ldr x0, [x1, #0x18]
    add x0, x1, #18
    bl _x18
.section __TEXT,__cstring,cstring_literals
L_format: .asciz "%d of 200\n"
