# What a built executable is seen to do on Linux

`baseline_driver/verified` reads a file of MIR and writes its executable. Its verdict says what the
written file is (`Built`). [`Observing.antt`](verified/specs/Observing.antt) says what that means
when Linux runs the file.

This is the Linux theorem. No process-level theorem covers a Mac run.

## The statement

Take a file built from a file of MIR (`Built`) and a claim proved of that MIR (`IsVerified`). Then,
on the model of Linux and of the processor:

- `can_load`: for a valid launch, the file can be loaded.
- `ordinary`: at every moment of every run, under any scheduler and through a kill, the claim holds
  of what has been seen, and some run of the MIR looks like it.
- `fair_explained`: under a fair scheduler, one run of the MIR explains the whole of a run that
  isn't killed.
- `fair_ends`: a fair run ends, if the calls that the claim assumes to return do return, and those
  that it counts stop.

## Premises

`Startup` is what has to have gone right before `main`, and it is two premises:

- `IsHost`: the machine and the launch are good enough for the program.
- `IsStart`: Linux did start the file, with that launch.

Startup can fail before `main`. Then nothing here says anything.

| Result | `Startup` | `Run-Fair` | `IsNeverKilled` | Also |
|---|---|---|---|---|
| `can_load` | no | no | no | a valid launch (`Launch-valid`) |
| `ordinary` | yes | no | no | the state is reachable |
| `fair_explained` | yes | yes | yes | |
| `fair_ends` | yes | yes | no | the claim is total; the calls it assumes to return don't hang; the calls it counts stop |

The last three hold for any allocator, that is, wherever the kernel puts a new mapping. It is a
variable of the statement, and nothing is assumed of it.

`Built` and `IsVerified` carry premises too: tables and settings are the usual ones (`IsUsual`), and
no static of the program points to one of the loader's (`IsVerified.loads`).

## Limits

- **Linux only.** No process-level theorem covers a Mac run.
- **System calls.** A program with a call that the theorem leaves out is built from what `main` and
  the statics reach, and refused if that still has one. Then `Built` says `kept`, and the claim about
  the file as compiled is still about the input (`Built.is_compiled`, `meets_when_run`). `is_built`
  of the input asks that the input has no such call, so it says nothing here; `is_built_kept` speaks
  of what was built. `tests/pruned:pruned_test` takes one such program and
  refuses one whose `main` reaches the call.
- **Memory order** is the processor model's: total store order, as on x86-64. AArch64 reorders more.
  The premises don't leave out a program that starts threads, and nothing is claimed about it
  ([`PORT.md`](../PORT.md), The order of memory).
- **Progress**: nothing is claimed beyond what `fair_ends` says.
- **Other files**: the verdicts of the baseline builder and of the O3 builder
  ([`o3_driver/verified`](../o3_driver/verified/src/main.rt), which shares these statements) establish
  `Built`. Nothing is claimed of a file with C code linked in, or one that the Quick builder made.

## Check it

```
bazel test --define=a64_logic=on //compiler/backend/aarch64/baseline_driver/verified:verified_verdict_test
```

and the same with `o3_driver/verified:verified_verdict_test` for the O3 builder.

Result: both pass on the version that this page came with. With the premise `Run-Fair` taken out of
`fair_explained`, the first target is refused: the proof needs a `Run-Fair run` where only
`IsNeverKilled` is left.
