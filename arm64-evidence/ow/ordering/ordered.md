# OW28. Ordering scalar loads and stores on AArch64

The Quick compiler orders its direct scalar integer loads and stores.
The compiler cannot query the verification model's ghost ownership
state at run time, so it conservatively orders these transfers even
when a private frame could have used a plain instruction.

| Part | Result and evidence |
| --- | --- |
| 28.1 | [ThreadOwners](owners/README.md) derives private stack ownership from the current sharing invariant. |
| 28.2 | [Selector](selector/README.md) checks each byte, stack validity, alignment and address range. |
| 28.3 | [Lowering](lowering/README.md) proves the four widths of zero-offset acquire and release lowering and their encoded words. |
| 28.4 | [Selected accesses](apart/README.md) establish cross-thread separation for the computed policy. |
| 28.5 | [Fence](lowering/src/Lib.antt) proves the word for DMB ISH. |
| 28.6 | [Dispatch and fallback](fallback/README.md) check the alignment test, branch targets, aligned transfer, fence placement and unaligned behavior. |
| 28.7 | [Virtual assembler](../../../rattle/compiler/backend/aarch64/virtual/src/lower.rt) implements ordered direct, indexed, immediate and extending integer transfers. |
| 28.8 | [Quick writer](../../../rattle/compiler/backend/aarch64/quick/encode/src/finish.rt) enables this path by default for individual virtual instructions. |
| 28.9 | [Emission probe](emission/README.md) ran Quick and matched 44 expected instruction words in eight load/store cases. |

## Guarantees and limits

A byte uses LDARB or STLRB. A bare SP is aligned under the ABI. For
other wider accesses, the emitter checks the low address bits without
changing flags and uses LDAR or STLR on the aligned path. The unaligned
path keeps the original ordinary transfer between DMB ISH barriers.
It orders the access while retaining its weak mark. The barriers cannot
prevent tearing. This path is for ordinary operations only.

The probe checked the bytes for unsigned transfers at [X0]. It did not
execute those bytes or formally verify the Rattle emitter. The AnTT
lemmas concern the instructions and ownership policy, with cached
dependencies. The Quick crate uses unproved linking. This result leaves
the baseline compiler's exact instruction proofs intact. It does not
extend to O3, baseline, floating point or vector operations, memory
operands inside arithmetic instructions, or every access in a Linux ELF.
