// SPDX-License-Identifier: Apache-2.0
// Darwin arm64 returns a pair of uint64_t values in x0 and x1.
// The conditional branch skips exactly one instruction in both versions.
.text
.p2align 2
.globl _lower
_lower:
    cmp x0, x1
    b.lo 1f
    b 2f
1:  mov x0, #0
    add x0, x0, x1
    mov x1, #1
    ret
2:  mov x1, #0
    ret

.globl _lower_or_same
_lower_or_same:
    cmp x0, x1
    b.ls 1f
    b 2f
1:  mov x0, #0
    add x0, x0, x1
    mov x1, #1
    ret
2:  mov x1, #0
    ret
