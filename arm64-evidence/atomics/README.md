# Generated atomic operations

These programs run the atomic operations of Rattle's library on each type,
ordering and form of storage, compiled by the Quick, O3 and baseline
generators. They check final values on a Mac, and the order of memory
accesses in the machine code.

| Program | What it holds | Functions |
| --- | --- | ---: |
| `pointer`, `static`, `slice`, `field`, `local`, `private` | One operation on an atomic behind a pointer, in a static, between two others in a slice, in a struct next to bytes, in the function's frame with its address shown to others, and in the frame unseen | 6 × 471 |
| `pairs` | Two operations on two words: load, store, swap, compare exchange or fetch-add, then any of these, with acquire and release, with `SeqCst`, or relaxed with a `SeqCst` fence between | 300 |
| `shared` | A stack local that its owner and three scoped threads change at the same time, or that guards plain data handed back and forth | 132 |

The 471 functions are the operations of the ten integer types, `AtomicBool`
and `AtomicPtr`, each with relaxed, acquire and release, and `SeqCst`
ordering. An integer function runs on 36 combinations of edge values.

## Results

On an Apple M2 Max with macOS 27.3:

| Generator | Compiler | Programs with the right output | Traces in order | Altered copies refused |
| --- | --- | ---: | ---: | ---: |
| Quick | main | 8 of 8 | 8,565 | 14,580 of 14,580 |
| O3 | main | 8 of 8 | 8,565 | 14,580 of 14,580 |
| Quick | release | 8 of 8 | 8,565 | 14,580 of 14,580 |
| O3 | release | 8 of 8 | 8,565 | 14,580 of 14,580 |
| Baseline | release | 8 of 8 | 8,565 | 14,512 of 14,512 |

`shared` was right in all 20 runs with each. Its 132 functions also pass
threads.py with two schedules each. The traces are of `pairs` and the matrix
without `private`.

"Main" is the `rattle/` tree 77c423930871, compiled by the release's
`rattle-host` ([main.json](main.json)). "Release" is the kit from source
7114c55084af ([released.json](released.json)). The files hold every report,
and the digests of the compilers, sources and programs. The release's were
gathered from the same commands before run.py existed.

The generators write these instructions, in the width of the type:

| Operation | Quick and O3 | Baseline |
| --- | --- | --- |
| Load | `ldar` | `ldar`, after `dmb ish` with `SeqCst` |
| Store | `stlr`, or `swpal` with `SeqCst` | `swpal` |
| Swap, fence | `swpal`, for a fence on a word of the own stack | the same |
| Integer add and subtract | `ldaddal` | the same |
| Compare exchange | `casal` | the same |
| Other updates | `ldar` and a loop with `casal` | the same |

## What is checked

[cells.py](cells.py) says what each operation has to do, from its definition.
The same programs written as Rust and compiled by rustc 1.100.1 print the
same.

1. **Values.** The Mac program prints a digest of every value that each
   function returned or left in memory, neighbors included.
2. **Same code.** The functions have the same bytes in the Mac program and
   in the Linux file that the next checks read. run.py compares every function
   under test, and it did for all of main's programs. For the release it did
   for `pairs`, and with the baseline also for `pointer` and the library's
   functions in it. In the other matrix programs three functions each were
   compared.
3. **Order.** [trace.py](trace.py) runs each function in a small emulator,
   [a64.py](a64.py), and records its accesses. Every access to the atomic has
   the width of its type, every read acquires and every write releases, as
   Rattle's library does for all orderings. A read-modify-write is one
   instruction, or a loop around one. A plain access before the operation
   can't pass its write, and one after it can't pass its read. The operations
   of a pair stay in order, except that with acquire and release alone a
   later read may pass an earlier write. A `SeqCst` fence is a full barrier.
   The rules are Arm's, as in
   [Suffices.antt](../../rattle/compiler/backend/aarch64/proofs/apart/specs/Suffices.antt).
4. **Threads.** [threads.py](threads.py) runs `shared` with its threads in
   that emulator. It changes threads at random points, also between the load
   and the exchange of a loop. While others can reach the local, every access
   to it is whole and ordered.

`--altered` then drops the acquire or the release of one instruction at a
time, halves its width, or lets it trade places with the plain access next to
it. Each altered function is refused. Some that traded places are refused
only because they crash or give a wrong value, and the reports say how many.

Two more controls are not our own alterations. In a program that never starts
a thread, O3 turns each integer read-modify-write into plain accesses
(`matrix.py OUT --alone`), and trace.py refuses those 360 functions. rustc's
`-O3` code for eight acquire loads in `slice` has a later plain load before
the `ldarb` or `ldarh`, joined to an earlier one as `ldp`, and it refuses
these too. With LLVM's `-aarch64-enable-ldst-opt=false` they pass.

## Run it

On an Apple Silicon Mac, with a `rattle-host` and the directory of an
installed native baseline compiler:

```sh
python3 -B arm64-evidence/atomics/run.py OUT --host PREFIX/bin/rattle-host --prefix PREFIX
```

It writes `OUT/results.json`. The builds alone take about half a minute each.

## A failed compare-exchange

A proof about the lowering. The baseline, Quick and O3 generators write one
sequence for a compare-exchange
([`compare_swap_is_casal`](../../rattle/compiler/backend/aarch64/virtual/specs/Ordered.antt)):

- a `cbz` on the expected value whose distance is the next word, then `casal`.
  Both outcomes of the branch run `casal` (`skip_none`, and the run proof of
  the sequence). Nothing is called between them.
- the word of `casal` has the acquire and release bits, whether the compare
  succeeds or fails (`casal_acquires_and_releases`).
- the branch is there for the failed compare, which releases nothing: with
  plain accesses around `casal`, the model runs in `../ow/ordering` show an
  outcome that the branch forbids.

On an Apple Silicon Mac with the Linux proof container:

```sh
rattle-bazel test --define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on \
    //compiler/backend/aarch64/virtual:assembler_test \
    //compiler/backend/aarch64/proofs/virtual_theory:virtual_theory_test
```

An emitter without the branch is refused. Not covered: Arm's rule itself, which
is assumed (the model runs are tests of it, not part of this proof), that a
generator uses this sequence for each compare-exchange of the source (the
finite test above reads that), and a program that never starts a thread, where
O3 makes a read-modify-write of plain accesses.

## What it does not show

- It is a test with finite inputs and no proof. The emulator is our own. It
  agreed with Unicorn 2.1.4 on random instructions, except where Unicorn
  compares signed values below 64 bits wrongly in `ldsmax` and `ldsmin`, and
  where Arm leaves the result open.
- It reads the order from the instructions and Arm's rules. It does not look
  for reordering on hardware. That is QU09.
- Main's baseline generator was not rebuilt, so its result is the release's.
- `private` is checked for values only, since no other thread can see it.
- The baseline has a `dmb ish` after each load from its tables, and main's
  Quick orders plain accesses too. There the plain accesses would mostly stay
  in order even with a weaker atomic, so the acquire and release of the
  instruction itself carry the result. The reports count this.
- `try_update`, and compare exchange with other pairs of orderings than
  relaxed with relaxed, acquire and release with acquire, and `SeqCst` with
  `SeqCst`, are not in the matrix.
