# What differs from `compiler/backend/runtime`

One line for each real file of the twin that is not a copy of x86's. A file that isn't here is x86's.
The folder `specs/` is the twin's own text of `runtime/specs/`: the same module names, so that the
crates that use `Rattle.runtime.specs` see the twin's when the variant is chosen (`aarch64/BAZEL.md`).

2026-12-21. The files of `specs/` were checked with `antt check` against N0a's mount, one module at a
time and then together, from an empty cache: 10 modules, 142 declarations admitted, 0 rejected, no hole,
no axiom (105 s). They are written from `src/*.rt` by reading, one fragment for each function, in the
order in which the function emits. The instruction counts of `UnmapCode`, `RemapCode` and `WakeCode`
(14, 28 and 10) are those of the machine code that `tests/native/run.sh` builds. Nothing proves yet that
a fragment is what its function emits: `Meets` does that, in H0.

| File | What differs, and why |
|---|---|
| `specs/Routines.antt` | The native instructions and registers (`x0` to `x5` take the arguments, the number is in `x8`, the result in `x0` and `x9`). Constants, additions and comparisons are the sequences that `ops::constant`, `ops::add` and `ops::compare` write (`Constant`, `AddNumber`, `CompareNumber`). No byte below `sp` is used: `wait`, `report` and `spawn` take 16 bytes of stack. Conditional jumps are two words (`RefersToLabel`). `LoadsAt` and `StoresAt` for a hole's slot and offset. Slots by `swpal` and `casal`, with no flags. The 48-bit space (`2^48`) only where the choice is the runtime's, the clamp of a stack size. The language's own number, 2^47 - 8192, for `remap` and for the refusal in `spawn` of a size that the language counts as zero (`FindsRegion`). A `dmb ish` before `main`. |
| `specs/Launch.antt` | `StartCode` of `launch.rt` and `thread.rt`: the stack pointer in `x19`, the settings in `x10`, `max_stack` of the AArch64 model (46,910,347,586,218). `RunsMain` and `RecordsSettings` as the twin has them. |
| `specs/Vdso.antt` | `__kernel_clock_gettime` (23 bytes), the machine 183, the dynamic section from 4032 and ending in the page, the call through `x30` with the frame record `x29`, `x30`. `CallCode` takes the form of the row too. |
| `specs/Object.antt` | `udf` for a panic, `brk` and `udf` for an overflow, and each routine of a call by the AArch64 number, the bits and the form of `Calls.antt`. |
| `specs/Inputs.antt` | The bounds are stored from `x2`, `x3`, `x4`, `x5`, `x6` and `x0`. |
| `specs/TheConstants.antt` | `vdso-EM_AARCH64` for `vdso-EM_X86_64`, no `linux-SYS_CLOCK_GETTIME`, and `vdso-PAGE_BYTES`. Not checked here: it re-exports what the generated `Rattle.runtime.types` has. The values of the 37 constants that it spells out are the twin's, and they equal x86's. |
| `specs/Calls.antt` | New. The table of `src/calls.rt` (301 rows: the AArch64 number, the `u32` bits, the form). Written by `tests/rows.py`. |
| `specs/Forms.antt` | New. The routine of each form: forms 0 and 1 (a call by its number, with a try of the vDSO for 1), the 17 that gain a directory, a flag or a zero (12 to 28, `at_forms` of `forms.rt`), and the choice of the others from the files below. Anything else is `Unwritten`, a fragment that nothing meets. |
| `specs/Flags.antt`, `specs/Stat.antt`, `specs/Times.antt`, `specs/Events.antt` | New. One fragment for each function of `src/flags.rt`, `stat.rt`, `times.rt` and `events.rt` (forms 2 to 7 and 24, 8 to 11 and 38 and 39, 29 and 35 to 37, 30 to 34), written by reading the Rust in the order it emits, with the T5 rules (`select` normalization, `utimes` microseconds, the epoll count and its mapping). 2026-12-21: 14 modules, 169 declarations admitted, 0 rejected, no hole, from an empty cache. Nothing proves yet that a fragment is what its function emits (H1/H2). |
| `tests/spec_lint.py` | New. Compares each function of `src/*.rt` that has a fragment in `specs/` (89 of them, with both forms of `stat`, `epoll_events` and `run_program`) with that fragment, instruction by instruction: the order, the registers, the offsets, the numbers, the conditions and the labels, and the numbers that the specs name (`MostEvents`, `max_stack` and the others) with the Rust constants. All equal, and a changed offset, number or condition is caught (tried on eight changes). It says nothing about what a fragment means. Run it with `python3 -I tests/spec_lint.py` after a change to `src/` or `specs/`. |
| `specs/Direct.antt` | New. `Direct`, `Near` and `Steady`: what a load or store reaches, and that code makes no jump and binds no label. |
| `specs/Lib.antt` | `Calls`, `Forms`, `Flags`, `Stat`, `Times` and `Events` are modules too. |
| `lemmas/Reach.antt` | New. Each jump of code under 128 MiB whose jumps are all `b` or `bl` reaches, so code whose whole is longer can still be finished. |
| `proofs/Answers/Kept.antt` | New. Each fn that takes the assembler keeps a failed one failed (`ensures kept`): each emit's operands are in range. Its contracts add `requires` on register arguments that the x86 runtime has no need of. |
| `proofs/Answers/Builders.antt`, `proofs/Answers/Finished.antt` | New. The goals of the functions that build a routine and of `finished` and `finished_reaching`. |
| `src/ops.rt`, `proofs/Answers/Ops.antt` | New clauses `appends` on the helpers: the fragment that each writes, and `value` on `is_stack_pointer` and `is_direct`, so that an answer knows the branch. A signed offset is stated for `pos n`. |
| `src/futex.rt`, `proofs/Answers/Futex.antt` | `wait` and `wake` have `meets`, and `store_timeout` has `appends`. |
| `src/vdso.rt`, `proofs/Answers/Vdso.antt` | `appends` on each helper of the lookup. |
| `src/inputs.rt`, `proofs/Answers/Inputs.antt` | `record_bounds` has `appends`. `copy_strings` and `pass_list` have no fragment, as on x86-64. |
| `src/lib.rt`, `proofs/Answers/Calls.antt`, `proofs/Invariants/Root.antt` | `system_call` and `system_calls` have contracts: each wanted call of the table has its routine. `finished_reaching` ends in `unreachable!()`, which the proof covers. |

`specs/Allows.antt`, `specs/Lemmas.antt` and `specs/Lemmas/Lists.antt` are x86's: the twin has the same
functions and nothing else is different. `theory/translate/` is a library of its own (H2-0).
