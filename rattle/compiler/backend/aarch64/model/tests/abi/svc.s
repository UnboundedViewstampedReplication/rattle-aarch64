// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
//
// svc.s: a system call (`getpid`) with x1 to x30, the flags and v0 to v31 planted. The registers are
// written to standard output as words after the call: x0 (the result) to x30, nzcv, then v0 to v31 in 16
// bytes each. The user machine of the model keeps all of them but x0.
.macro plant r, k
    movz \r, #(0x100 + \k)
    movk \r, #0xA5A5, lsl #48
.endm
.text
.globl _start
_start:
    mov  x0, #0xA0000000
    msr  nzcv, x0
    plant x1, 1
    plant x2, 2
    plant x3, 3
    plant x4, 4
    plant x5, 5
    plant x6, 6
    plant x7, 7
    plant x9, 9
    plant x10, 10
    plant x11, 11
    plant x12, 12
    plant x13, 13
    plant x14, 14
    plant x15, 15
    plant x16, 16
    plant x17, 17
    plant x18, 18
    plant x19, 19
    plant x20, 20
    plant x21, 21
    plant x22, 22
    plant x23, 23
    plant x24, 24
    plant x25, 25
    plant x26, 26
    plant x27, 27
    plant x28, 28
    plant x29, 29
    plant x30, 30
    movi v0.16b, #1
    movi v1.16b, #2
    movi v2.16b, #3
    movi v3.16b, #4
    movi v4.16b, #5
    movi v5.16b, #6
    movi v6.16b, #7
    movi v7.16b, #8
    movi v8.16b, #9
    movi v9.16b, #10
    movi v10.16b, #11
    movi v11.16b, #12
    movi v12.16b, #13
    movi v13.16b, #14
    movi v14.16b, #15
    movi v15.16b, #16
    movi v16.16b, #17
    movi v17.16b, #18
    movi v18.16b, #19
    movi v19.16b, #20
    movi v20.16b, #21
    movi v21.16b, #22
    movi v22.16b, #23
    movi v23.16b, #24
    movi v24.16b, #25
    movi v25.16b, #26
    movi v26.16b, #27
    movi v27.16b, #28
    movi v28.16b, #29
    movi v29.16b, #30
    movi v30.16b, #31
    movi v31.16b, #32
    mov  x8, #172
    svc  #0
    // The registers go to the stack, below the old pointer, which the call has not changed.
    sub  sp, sp, #768
    stp  x0, x1, [sp, #0]
    stp  x2, x3, [sp, #16]
    stp  x4, x5, [sp, #32]
    stp  x6, x7, [sp, #48]
    stp  x8, x9, [sp, #64]
    stp  x10, x11, [sp, #80]
    stp  x12, x13, [sp, #96]
    stp  x14, x15, [sp, #112]
    stp  x16, x17, [sp, #128]
    stp  x18, x19, [sp, #144]
    stp  x20, x21, [sp, #160]
    stp  x22, x23, [sp, #176]
    stp  x24, x25, [sp, #192]
    stp  x26, x27, [sp, #208]
    stp  x28, x29, [sp, #224]
    str  x30, [sp, #240]
    mrs  x0, nzcv
    str  x0, [sp, #248]
    add  x1, sp, #256
    st1  {v0.16b, v1.16b, v2.16b, v3.16b}, [x1], #64
    st1  {v4.16b, v5.16b, v6.16b, v7.16b}, [x1], #64
    st1  {v8.16b, v9.16b, v10.16b, v11.16b}, [x1], #64
    st1  {v12.16b, v13.16b, v14.16b, v15.16b}, [x1], #64
    st1  {v16.16b, v17.16b, v18.16b, v19.16b}, [x1], #64
    st1  {v20.16b, v21.16b, v22.16b, v23.16b}, [x1], #64
    st1  {v24.16b, v25.16b, v26.16b, v27.16b}, [x1], #64
    st1  {v28.16b, v29.16b, v30.16b, v31.16b}, [x1], #64
    mov  x0, #1
    mov  x1, sp
    mov  x2, #768
    mov  x8, #64
    svc  #0
    mov  x0, #0
    mov  x8, #93
    svc  #0
