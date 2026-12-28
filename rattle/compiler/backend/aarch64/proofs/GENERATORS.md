# What is proved of the dev (quick) and optimizing (O3) generators

For each property: the theorem that states it, and what has no statement or control yet. A theorem here covers one function of a single-thread run. Paths are under `compiler/backend`. `Q` is `aarch64/quick`, `E` is `aarch64/proofs/codegen/quick/emission`, `P` is `codegen/optimizing/passes`, `O` is `aarch64/o3`. A "control" is a false version that the proof refuses. A "kept" one is a check file in the tree. A "planted" one was a wrong line put into the generator by hand once: the named test refused it at that line's proof, and passes without it.

## The dev generator

| Property | Stated by | Control, and what is missing |
|---|---|---|
| Each instruction form that the encoder writes is the instruction that the processor model decodes; other forms are declined | forms: `ensures` of `aarch64/quick/encode/src`, the `after_*` lists of `encode/specs/{Adding,Floating,Jumping}.antt` (`a64_encode_test`); decoding: `round_trip`, `aarch64/theory/processor/src/Decoding.antt` (`a64_processor_test`); refusal: `declines` of `finish`, `encode/src/lib.rt` | Kept, `generator_controls/specs/Encoder.antt`: a wrong operand and a changed word of `add` are not it; an operand that the form cannot hold writes nothing |
| Values of the function stay in their registers and slots through a straight run of code, also across spills and reloads | `AreHomes` (with `reloads_have_slots`), `Q/machine/specs/Allocated.antt`; `Shows` (`are_at_home`, `in_its_source`), `Q/machine/specs/Internal/Shows.antt`; kept by `E/lemmas/Moves.antt` | Planted: a reload from the next slot |
| Branches, back edges and joins keep the live values | `at_label`, `at_jump`, `at_branch`, `E/lemmas/Jumps.antt`; `at_turn`, `E/lemmas/Turns.antt` | Planted: a branch on the opposite test |
| Too little stack, and a call of a trap routine, end as the contract names | `Overflows`, `HasStopped`, `codegen/common/interface/specs/Boundary.antt`; `Emitted.opens`, `specs/Emitted.antt` beside it; `check_stack`, `Q/encode/src/control.rt` | Planted: the stack check on `sp` instead of the frame's end. Missing: a hardware trap (`brk`): a stuck program allows anything (`at_unreachable`), so no theorem says that it stops |
| Every function that is accepted does what its MIR does | `ensures is_compiled` of `compile`, `Q/src/lib.rt`, from `flat_is_correct`, `codegen/quick/stages/lemmas/Theorem.antt` (`flat_test`); what is declined: `codegen/quick/README.md` | The three planted faults above |

## The optimizing generator

| Property | Stated by | Control, and what is missing |
|---|---|---|
| Each native instruction form and refusal; declined functions go to another generator | `ensures` `drafted`, `undeclined`, `written` of `O/assemble/src/lib.rt`, `is_declined` of `src/walk.rt` (`x64_assemble_test`); `round_trip` as above. A declined function goes to the baseline generator, whose theorem is `proofs/x64_refinement`; a release build has no fallback to the dev generator | Planted: an add written as a subtraction |
| Arithmetic and memory accesses of the optimized MIR become the selected instructions | `IsSelectedAfter` to `IsSelectedFrom`, `P/specs/Internal.antt`; `Refines`, `P/specs/Allocated.antt` | Planted in the writing of bytes: an add as a subtraction, a load into the wrong register. Missing: a control on selection itself |
| Uses still see their definitions after register allocation, spills included; a clobbered register is refused | `ensures allocated` of `P/check_alloc/src/lib.rt` (the allocator itself is not trusted) | Kept: `codegen/optimizing/theory/back/alloc/tests` (`merged_tests_test`): a line cannot read a register that was scribbled on |
| Exits and branch offsets after layout are those from before it | `IsAllocatedFrom` and `run`'s `refines`, `P/src/lib.rt`; `ensures rewritten` of `O/emit/src/lib.rt`; `labels` of `O/assemble/src/lib.rt`; `RefersToLabel`, `aarch64/assembler/specs/Assembler.antt` | Planted: a skip over one instruction too many |
| Each accepted function, from MIR to bytes | `ensures is_compiled` of `codegen/optimizing/src/lib.rt` (`proofs/codegen/optimizing:o3_test`); `o3_driver/verified` for the program that runs it | The planted faults above. A named refusal and a named accepted function: below |

`bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/o3_exhibits:o3_exhibits_test` holds two named cases:

- Refused: a list of items that starts with a rotation of vector lanes is never assembled (`rotating_lanes_are_refused`, from `assemble`'s `undeclined`). This is the assembler's stage; `compile`'s contract states no refusal.
- Accepted: the 112 words that O3 wrote for a loop that adds the numbers of a slice. They are given as data, so no theorem says that the generator writes them, or that `compile` accepts this function. The processor model reads each as an instruction, and a changed bit of the loop's branch is another instruction.

The kept encoder controls: `bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/generator_controls:generator_controls_test`.

## Calls between functions of different generators

`bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/mixed_calls:mixed_calls_test`. The dev generator and O3 ensure one `IsCompiled`, so any two functions that either accepted and that are loaded on one host serve each other's direct calls (`mixed`, from their own theorems). The baseline generator's theorem is of another form, and nothing here links it. A program whose functions come from O3 and, where O3 declines, from the baseline generator is covered as a whole: `executable` of `aarch64/o3_driver` ensures `IsBuiltFrom` for it. At the call, the stack pointer is a multiple of 16 and above the limit. At the return, the stack pointer and the callee-saved registers are restored. The value, and what memory may have changed, are in the exit's `is_return`; no statement here names the caller's spills. Of eight word arguments, six go in registers and two at `[rsp]` and `[rsp + 8]`; a wrong offset is refused. Not covered: calls through a descriptor, foreign callbacks, and a program as a whole.

A whole program that mixes O3 and the baseline generator, from MIR to bytes: `MIXED_BUILD.md`.

Neither table says anything of a whole program, of several threads or of foreign code.
