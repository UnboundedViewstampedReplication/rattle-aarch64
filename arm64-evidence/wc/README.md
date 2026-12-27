# Darwin ARM64 checks

These checks use this tree's A64 decoder, instruction semantics and
assembler. The AnTT checks use the ordinary cache and native extensions.
Each record identifies the checker and module hashes and reports cache
reuse. A passing implication applies under its stated premises.

## WC03. Reserved register and stack

| Check | Evidence |
| --- | --- |
| 1. X18 and SP write semantics | [Base](src/Base.antt) distinguishes register 31 as a zero destination or the stack pointer. |
| 2. Integer instructions | [Arithmetic](src/Arithmetic.antt) covers MOVZ, MOVK, ADD and SUB with immediate or register operands, SUBS, MUL including the MADD alias, AND, ORR and EOR. |
| 3. Memory | [Memory](src/Memory.antt) covers LDR, STR, LDRB, STRB, LDP and STP. It also handles halfword and word scalar transfers and both writeback modes. |
| 4. Control | [Control](src/Control.antt) covers ADRP, B, B.cond, CBZ, CBNZ, BL, BLR, RET and NOP. |
| 5. All finite prefixes | [Sequence.run](src/Sequence.antt) fetches at the current PC and uses the production decoder. All states on the path retain the initial X18 and an SP divisible by 16. |
| 6. Generated sequences | [NativeFrame](src/NativeFrame.antt) and [Frame](src/Frame.antt) check two concrete prologues against [linked Mach-O words](records/frames.txt). |

Each step must complete successfully and meet the operand restrictions.
The incoming SP is aligned. Explicit destinations and writeback bases
cannot overwrite X18. Ordinary stack adjustments are multiples of 16.
Reading X18 is distinct from changing its value. This is a preservation
theorem, not a claim that the compiler never reads X18.

For the generated cases, the model executes each listed word and derives
the alignment required by the register-to-SP copy. The native driver
reserves 128 bytes. The hosted example reserves 368 bytes on the normal
signed GE branch, skipping the overflow branch. Exact subtraction
requires a 64-bit SP with enough room. The proof does not establish
memory permissions, loader correctness or coverage of every Mach-O path.

[AnTT output](records/abi.txt) covers 56 declarations. Reproduce in a
disposable Linux AArch64 `rattle/` directory after preparing the
[proof view](../ow/theory/FiniteProcess.md#reproduce-the-scoped-check)
through `view.sh`, with `ANTT` set to an absolute checker path.

```sh
bash ../arm64-evidence/wc/check.sh Base Arithmetic Memory Control Sequence Frame NativeFrame
```

On Apple Silicon, from the repository root, use `rattle-mac macos/hello.rt
-o hello` and `python3 arm64-evidence/wc/frames.py native hello`.
The native case was built on macOS 27.3 using the local kit at source
`7114c55084afe0d55b4663c2658c347ab14217e5`. The hosted case uses the
saved PU04 hello image. Use `frames.py hosted PATH` on that image or
an equivalent build. The check compares the actual section words
at the stated offsets. Other compiler versions can produce other code.

## WC05. Darwin processor

[The instance](src/Processor.antt) has the repository's
[`RattleFunction.Processor` type](../../rattle/compiler/backend/aarch64/proofs/refinement/function/src/Processor.antt).
It models a native fixed-signature function boundary. Rattle's
[internal convention](../../rattle/compiler/backend/aarch64/PORT.md#registers)
remains separate.

| Check | Evidence |
| --- | --- |
| 1. Register roles | [Roles](src/Roles.antt) assigns X0 through X7 to arguments, X0 to the scalar result, X8 to indirect results, X9 through X15 to temporaries and X16 and X17 to linker scratch. X18 is reserved. X19 through X28 are preserved, X29 is the frame pointer and X30 holds the return address. |
| 2. Passing arguments | [Calling.Entry](src/Calling.antt) requires a declared direct target with matching signature, entry in the image and a 16-byte aligned stack pointer within the stack bounds. The index proof identifies the actual argument register. |
| 3. Returning | [Calling.Exit](src/Calling.antt) checks X0, the saved link address, restored SP, X18 through X29 and the low 64 bits of V8 through V15. |
| 4. Executing | [DarwinStep](src/DarwinStep.antt) requires fetch from the image, decoding, a supported step and suitable memory rights. WC03 gives the reserved register and alignment conclusions. |
| 5. Composition | [Processor.identity](src/Processor.antt) runs a fetched RET on an arbitrary one-word input at a valid entry and derives the interface's return relation with unchanged memory. |

This instance admits zero through eight register arguments and one
result, all `u64`. It has no stack arguments, lent result area, dynamic
witness tables, variadic calls, pointers or aggregate results. The
identity example requires the RET to be present in the image. No
compiler-wide calling convention or function simulation is claimed.

[Scoped record](records/processor.txt). From the view used for WC03 run
`bash ../arm64-evidence/wc/check.sh Roles Calling DarwinStep Processor`.

## WC12. Four-way instruction comparison

[The fixed 26-instruction comparison](oracle/README.md) connects
Rattle's actual assembler, Lean, AnTT and native execution on an
Apple M2 Max. Both models agree on all 442 recorded state fields
across 34 steps. See [the input rows](records/before.txt) and
[hardware outputs](records/after.txt).
