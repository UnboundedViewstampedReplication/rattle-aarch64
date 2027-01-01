# Darwin ARM64 checks

**11 of 11 requested checks passed.** Run `python3 -IB arm64-evidence/wc/status.py`
from the repository root to verify the recorded results and input hashes.
This command also regenerates the WC14 declarations in memory and checks
their hashes. The sections below explain how to rerun the actual checks.

| Item | Result |
| --- | --- |
| [WC03](#wc03-reserved-register-and-stack) | 56 checked declarations including two generated Mach-O prologues |
| [WC04](macho/README.md) | 284 checked declarations for a Mach-O writer and loader and the fetch of each word, on a signed file from LLD, which exits with 42 on Apple Silicon, and a program that Rattle compiled, with 11 changed files refused |
| [WC05](#wc05-darwin-processor) | 48 checked declarations for fixed integer calls |
| [WC06](exit/README.md) | 97 checked declarations for exit status 42 and the sum of all pairs, with 11 altered versions rejected and the words run on Apple Silicon |
| [WC07](max/README.md) | 89 checked declarations for the unsigned maximum of all pairs, with 15 altered branches rejected |
| [WC08](#wc08-stack-spill) | 81 checked declarations for a 16-byte frame and every `u64`, with six altered programs that fail |
| [WC09](compose/README.md) | 202 checked declarations for a caller and the addition in one simulation, with argument passing, return and preserved state, and 13 altered versions rejected |
| [WC10](expression/README.md) | A compiler of constants, sums, differences and products, correct for every expression and all arguments. WC11 has its theorems and counts. |
| [WC11](expression/README.md) | 251 checked declarations for that compiler with AND, OR, XOR and choices by six comparisons, with the same result and preservation theorem on every path, 29 altered versions rejected and 840 expressions run in an emulator |
| [WC12](#wc12-four-way-instruction-comparison) | 34 hardware steps, 442 matching fields per model |
| [WC14](#wc14-kernel-checks) | 535 successful checks and one expected rejection |

[52 encoding cases](cases/README.md) (WC13) add a second set of operands, five kinds of instruction and
15 mutations to the comparison of WC12.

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
| 6. Generated sequences | [NativeFrame](src/NativeFrame.antt) and [Frame](src/Frame.antt) check two concrete prologues against [linked Mach-O words](records/frames.txt). [linked_words.py](../linked_words.py) looks for them, and for the other sequences that proofs write out, in a program built now. |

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
-o hello
--unproved` and `python3 arm64-evidence/wc/frames.py native hello`.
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

## WC08. Stack spill

[Spill](src/Spill.antt) proves a six-instruction function on the
[WC05 processor](#wc05-darwin-processor), for every `u64`. It stores its
argument in a 16-byte frame, clears the register, and returns what it
loads back.

```asm
sub sp, sp, #16
str x0, [sp, #8]
mov x0, #0
ldr x0, [sp, #8]
add sp, sp, #16
ret
```

| Obligation | What is proved |
| --- | --- |
| Value | `round_trip` ends in the interface's `Returns` with the argument as the result. As the reload begins, X0 is zero and the slot holds the argument. |
| Every run | At each of the six instructions the processor can go on, and any step that it can take keeps the conditions below (`Runs`). |
| Frame | SP stays between its value at entry and 16 below, inside the stack, and is restored. Every byte outside those 16 is unchanged throughout. `least_rights` needs access to these 16 bytes and no others. |
| Reserved register | X18 has its value from entry in every state. |
| Alignment | SP is a multiple of 16 in every state, and the slot's address a multiple of 8. |
| Words | `encoded` shows that Rattle's assembler gives these six words. |
| Any other spill | `recovered` covers a 64-bit store and a later load with any registers and addressing, if the address is the same and nothing in between changes the eight bytes. |

The premises are a valid WC05 entry with one argument, the six words in
the image, 16 free bytes of stack, a stack that ends by 2^48 and code
that ends by 2^64. [SpillCases](src/SpillCases.antt) builds a program,
an image and an entry state that meet all of them for each `u64`. It
also runs six altered programs from one concrete state:

| Change | Outcome |
| --- | --- |
| Reload from `[sp]` | Returns 0 for 42 |
| Spill X1 | Returns 0 for 42 |
| Clear X18 instead of X0 | Returns 42, X18 lost |
| Free 0 bytes | Returns 42, SP 16 too low |
| Spill to `[sp, #16]` and reload from there | Returns 42, overwrites the caller's stack |
| Reserve 8 bytes | The store faults on a misaligned SP |

The six instructions were written for this check. They are not compiler
output, and the theorem does not say that the compiler's spills have
this form. Nothing ran on an Apple processor here.

[Record](records/spill.txt), from an empty cache. From the view used for
WC03 run `bash ../arm64-evidence/wc/check.sh Spill SpillCases`.

## WC12. Four-way instruction comparison

[The fixed 26-instruction comparison](oracle/README.md) connects
Rattle's actual assembler, Lean, AnTT and native execution on an
Apple M2 Max. Both models agree on all 442 recorded state fields
across 34 steps. See [the input rows](records/before.txt) and
[hardware outputs](records/after.txt).

## WC14. Kernel checks

| Operation | Checked result |
| --- | --- |
| [Encode](records/matrix.txt) | AnTT's encoder produced the same four bytes as the Rattle assembler for all [250 distinct words](records/vectors.tsv). |
| [Round trip](matrix/Readback.antt) | Reading those bytes in little-endian order and applying the production decoder recovered all 250 canonical instructions. |
| [Step](records/steps.txt) | The kernel checked 35 equalities over 13 fields each. The first 34 reuse WC12 hardware observations. A hand-derived SUB case wraps zero to 2^64 minus 37 and preserves NZCV. |
| [One-bit control](records/matrix.txt) | Changing only the expected MOVZ word from `d2a24680` to `d2a24681` made AnTT reject the equality. The low byte was 128 and the altered expectation was 129. |

The [inputs](matrix/vectors.py) cover 26 forms. The first word in each
family must agree with WC12. The other cases vary registers, shifts,
immediates and nonnegative offsets, including unscaled accesses and
maximum forward branch distances. MUL uses the decoder's canonical
MADD with a zero addend. These are concrete checks, with no universal
claim about other operand combinations.

### Replay WC14

1. On AArch64 Linux use the same staged compiler, native harness crates
   and environment as [WC12](oracle/README.md#replay). The probe uses
   the harness object crate and links with `--unproved`. See the
   [compiler and input hashes](records/compiler.txt). From the repository
   root run the following to produce fresh words.

   ```sh
   words=$(mktemp)
   bash arm64-evidence/wc/matrix/compiler.sh > "$words"
   cmp "$words" arm64-evidence/wc/records/vectors.tsv
   ```

2. From the disposable Linux `rattle/` proof view used for WC03, with
   `arm64-evidence/wc` available alongside `arm64-evidence/ow`, run
   the two checks below. Set `ANTT` to the absolute checker path.
   Omitting the argument to `check.sh` uses the recorded words.

   ```sh
   bash ../arm64-evidence/wc/matrix/check.sh "$words"
   bash ../arm64-evidence/wc/matrix/steps.sh
   ```

The [runner](matrix/check.sh) requires zero holes, all 500 positive
encoding and round trip checks, and a type mismatch for the changed
word. The [step runner](matrix/steps.sh) checks 35 more declarations.
The negative control is separate from the 535 passing checks.

## Calls, veneers and the load address

A call reaches its function either directly or through a veneer of three
words. The linker adds veneers to the code of a large program, and a Mac
executable keeps those words and distances. [Relax](relax/Relax.antt)
proves on the model's decoder and steps, for the words that `fill` makes:

| Theorem | Statement |
| --- | --- |
| `call_arrives` | A `bl` whose target is within 128 MiB goes there and keeps the return address. |
| `veneer_arrives` | `adrp`, `add` and `br x16` go to any target in page range, when the veneer is in one page. |
| `rebased` | A base that is a multiple of 4096 changes no field of a call or veneer. The Mac writer's `0x1_0100_0000` is one. |

[RelaxCases](relax/RelaxCases.antt) links three functions that call each
other with the linker's `with_veneers` and `relocate`, for all eight
choices of short or long calls. Near each other, all arrive. With one
function 200 MiB away, the two calls across that distance must be long:
the other six choices are refused and none arrives. These eight runs are
computations on two layouts. The general theorems are about one call.
That the linker puts veneers on every branch of a function once the
program is large is in its own contract, not here.

On AArch64 Linux, with a built checker:

```sh
ANTT=/path/to/antt bash arm64-evidence/wc/relax/check.sh
```

It checks every declaration from an empty cache, then that the checker
refuses a veneer that jumps through x17, a short call accepted across
200 MiB and an edit of `add` that drops a register bit.

## Reserved and kept registers through relocation

The Mac ABI reserves X18. A Rattle function keeps x19, x20, x21, x27,
x28, x29 and `sp`, which stays a multiple of 16
([registers](../../rattle/compiler/backend/aarch64/PORT.md#registers)).

[Relocated](relax/Relocated.antt) covers the linker's three edits of an
instruction on this path: `b`/`bl`, `adrp` and `add`. For any word with
the field's opcode, `fill` changes the immediate alone. With a target in
range, the edited word is an instruction of the same form with the same
registers, so by [WC03](#wc03-reserved-register-and-stack) a step of it
keeps X18 and the alignment of `sp` (`edited_jump`, `edited_page`,
`edited_add`). A field on another opcode and a target 200 MiB away are
outside the premises (`mismatched`, `out_of_range`). The linker itself
compares ranges, not opcodes.

[reserved.py](relax/reserved.py) scans the program's code of a built
executable, on a Mac:

```sh
python3 -IB arm64-evidence/wc/relax/reserved.py --controls hello
```

For `macos/hello.rt` on macOS 27.3 it read 23,588 words and 151
functions: x18 is never named, every immediate change of `sp` is a
multiple of 16, and no function writes x19, x20, x21, x27 or x28 without
saving it. It refused three patched copies. This is a scan of one file,
not a proof. It finds functions by the baseline prologue, and it can't
follow `mov sp, xN`. Outside both checks are libSystem, the C and
assembly runtime in `__TEXT` and foreign objects.

## A built Mac executable holds its linked image

`rattle-native`, the default, writes the Mac file from the linked AArch64
image; by `--apple-link`, Apple's assembler and linker do. Nothing proves
what either does, so the claim is about one file at a
time: the file they wrote holds the image. [Holds](relax/Holds.antt)
states the comparison and proves what it gives, in the loader model of
[WC04](macho/README.md), for any file that the model takes. No premise
bounds the size of the image or the file, or counts relocations.

| Theorem | Statement |
| --- | --- |
| `placed` | Each segment starts on a 16 KiB boundary, in the file and, at any 16 KiB slide, in memory. |
| `fetched` | If `words_hold` accepts the code, the processor fetches at each index the image's word, or the image has `svc` there and the file a `b` that the decoder sends to a stub. |
| `stub_at`, [returns](relax/Returns.antt) | The stub is the ten expected words, and its `adrp` and `add` leave the address after the call in x17. |
| `bytes_hold` | A segment with the image's bytes holds them in memory, with zeros behind them: read-only data, variables and thread locals' first values. |
| `reach_of` | An accepted branch is within 128 MiB, so a stub further off is refused. |
| `page_range` | `adrp` reaches any target in an image under 4 GiB, less a page. |
| `entry_fetched` | Where the pointer that starts the program is a word of the code and the image has no `svc` there, the processor fetches the image's word at it, at any 16 KiB slide. |
| `keeps_alignment`, `keeps_alignment_at` | By Apple's route the image starts at 0x1_0100_0000, so an alignment up to 16 MiB survives. `rattle-native` puts it at another multiple of 16 KiB, which keeps alignments up to 16 KiB. The language allows up to 4 KiB. |

Distances are the image's, and the base is a multiple of 4096, so by
[rebased](relax/Relax.antt) `bl`, `adrp` and `add` keep their fields. What
the image itself says, its layout and relocation of the objects, is the
Linux linker's theorem. [HoldsCases](relax/HoldsCases.antt) computes one
accepted call and two refused ones. `relax/check.sh` checks all of it.

[holds.py](relax/holds.py) runs the comparison on a real build, on a Mac:

```sh
python3 -IB arm64-evidence/wc/relax/holds.py PREFIX macos/hello.rt --controls
```

`PREFIX` is an installed bootstrap compiler. It builds the image and the
executable with it. For `macos/hello.rt` on macOS 27.3: 23,348 words of
code, 24 system calls through their stubs, the data and the entry held,
and four patched files were refused.

For `rattle-native`, built from this checkout:

```sh
python3 -IB arm64-evidence/wc/relax/holds.py PREFIX macos/hello.rt --native
```

It checks the file of `macos/hello.rt`, with the stubs behind the code, and
that of an image whose code reaches the variables, with the stubs in
`__RSTUBS` before the guest. On macOS 27.3 both held. In each, five patched
files were refused: the four above and a launcher that enters one word on.
There the entry is read from the launcher's six words and the distance that
it adds, not from a pointer to the image.

Limits. The script is a second writing of the comparison, not extracted
from it, and the kernel doesn't run it on the file. Only the script checks
the premise of `entry_fetched`, from the pointer `_rat_entry`, and that no `svc` is left
in a function; dyld's rebasing of that pointer is trusted. The host's
runtime, its stubs' three references and libSystem are outside it.

### Which objects, and which bytes

`holds.py PREFIX SOURCE --objects` names by SHA-256 every object that the
image is linked from, the image and the executable, and links the objects
again to the same image. It reads the executable back from disk, so what a
disk write or Apple's tools did to it is inside the comparison. By `fetched`
and `stub_at`, its code is the image's words and, at each system call, one
branch to a stub that returns to that call. An object with a changed byte is
refused by the linker, and the executable doesn't pass against an image
linked with another object.

Unchecked handoffs:

| Handoff | What is trusted |
| --- | --- |
| Source to object files | The compiler, unless the build is run with its proofs. |
| Object files to image | The linker, which this build does not prove. Linking twice shows only that it is repeatable. |
| Image to assembly text | [macos.rt](../../rattle/compiler/cli/src/macos.rt); its result is compared, the routine is not proved. |
| The script's reading of the files | `holds.py`, a second writing of `Holds.antt`. |
| The file on disk to the running process | Apple's code signature check and dyld, and the host's runtime. |

## The loader and stack premises hold together

[Launch](relax/Launch.antt) models the process at its start: the host's
code and variables, the image at 0x1_0100_0000, one page of imports after
it, a page that nothing may touch, a 128 MiB stack, the thread's frame,
and `pc` and `sp`.

| Theorem | Statement |
| --- | --- |
| `constructs` | For every image under 1 TiB, at every 16 KiB slide under 2^45: no two ranges overlap, all end below 2^46, `pc` is in the image and `sp` is aligned and in the stack. |
| `overlap_refused` | Any placement whose stack and image share an address doesn't fit. |
| `stack_on_image`, `past_the_bound` | Two computed placements that are refused. |

`relax/check.sh` checks them, and refuses a construction whose stack starts
on the page of imports. This is a witness that the premises aren't empty,
not a statement of where macOS puts anything. The other registers, the
words that the shim builds on the stack and what the host's page holds are
not modeled, and the range of a stub's `b` to the gate is not part of it.

## A process through `getpid` and exit

[A modeled Mac process](getpid/README.md) asks for its ID and exits, and MIR
allows what it shows, under named rules for the system-call gate.

## A foreign call with an argument on the stack

[The adapter](adapter/README.md) that Rattle's link writes for a C function of
nine arguments passes them as C takes them. The C function is trusted.

What the builder on AArch64 Linux proves of these handoffs, and how a changed byte is noticed, is in
[HANDOFFS.md](HANDOFFS.md).
