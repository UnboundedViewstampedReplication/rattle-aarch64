# Fenced Linux syscall wrappers on AArch64

[This module](src/Lib.antt) checks the wrapper lists using the
[production A64 step function](../../../../../rattle/compiler/backend/aarch64/model/a64/src/Step.antt).
Each list sets X8 with MOVZ, executes DMB ISH, SVC, and on return another
DMB ISH. Returning and translated calls then copy X0 to X9.

| Wrapper | SVC | Bytes | Stock fragment after barrier erasure |
| --- | --- | ---: | --- |
| Raw | #0 | 16 | `RawCalls` |
| Returning | #0 | 20 | `Calls` |
| Translated | Named label | 20 | `CallsNamed` |

* `raw`, `returning` and `translated` connect the erased lists to
  [Routines](../../../../../rattle/compiler/backend/aarch64/runtime/specs/Routines.antt).
  `extent` derives the length of the fenced list from the assembler's
  placement and instruction range witnesses.
* `suspend`, `number` and `suspended_pc` show that the same trap is taken
  with X8 set to the 16-bit service number. All state agrees except for
  the saved PC, now at byte 12 instead of 8. The post-call DMB remains
  pending even when the kernel never returns.
* `resume`, `returned` and `returned_pc` allow arbitrary kernel updates
  with matching returned states up to the extra word of PC displacement.
  A 64-bit result in X0 reaches X9 for returning calls. The final PC
  advances to byte 16 or 20 modulo 2^64.
* `dmb` checks encoding and decoding of 0xD5033BBF. `accesses` identifies
  the two fence accesses and the absence of an ISA memory access for SVC.
  In [Decoded](../../../../../rattle/compiler/backend/aarch64/proofs/apart/specs/Decoded.antt)
  a DMB is an empty locked action. `drained` proves that its issue
  requires the caller's store buffer to be empty.
* In the separate [Arm ordering model](../../../../../rattle/compiler/backend/aarch64/proofs/apart/specs/Suffices.antt),
  `across` derives `Before` between user effects on opposite sides of the
  two fence events from their thread program order. `ordered` also
  derives both edges to and from any represented intervening effect.

The ordering model omits kernel execution. It cannot establish that the
kernel performs a transfer as a same-thread effect. The ISA proof assumes
execution of the listed instructions and the specified return correspondence.
It leaves fetch, relocation, OS resumption, and the emitter's exact code
proof outside its scope. The stock fragments still describe shorter code.

## Reproduce

Use the [AArch64 proof view](../../../theory/view.sh) in a disposable
checkout. Set `FENCE_MOUNTS` to the generated `rattle/build/mounts` and
`ANTT` to the checker, then run `python3 -B check.py` here. The script
compares the mounted runtime specification with the source tree and
stages the imports in a temporary directory. The [receipt](checked.txt)
records a cache-enabled incremental check. All 152 imported modules and
26 of 27 declaration groups came from cache on the final invocation.
