# Declared C functions on a Mac

The Mac theorem of `macrun_theorem` for a program whose code without MIR is its declared C functions, taken at their
contracts: for every finite chain of Mac turns, what is seen is permitted by source runs in which each declared function
answers with its reply.

    bazel test --define=a64_logic=on --define=a64_assembler=on \
        //compiler/backend/aarch64/proofs/refinement/declared:declared_test

- `specs/Contracts.antt`: a reply, and the premise of `HoldsProgram` made from one assumption for each function.
- `specs/Theorem.antt`: the theorem.
- `specs/Fair.antt`: what the source allows covers each fair run (`mac_declared_fair`, `mac_both_fair`), and for an
  accepted image the premises about the start and about the calls can hold together (`mac_both_premises`).
  A run is fair if from each time on each thread takes a turn unless it may stay in its call, and each store lands.
- `specs/Example.antt`: `declared_both` of `macos/declared/declarations.rt`. A reply meets its contract; one with a
  changed result is refused.
- `specs/Witness.antt`: two words, `and w9, w0, w1` and `ret`, that run as that reply says (`both_declared`), so the
  assumption can be met. They are written by hand in the registers of this backend's own calls.

## Assumed of C

For each declared function (`RunsAsDeclared`), and proved of no C code:

- Contract: the reply is the one the declaration's contract speaks of.
- One fixed reply for each list of arguments and result type.
- It returns.
- No aliasing: it keeps and writes nothing that it was given.
- No callback.
- No memory operation and no system call.
- No `errno`.
- All of the code under the function's symbol runs so, any adapter included.

There is no theorem that no code meets a wrong reply for these words: that would need a concrete linked image and a run
of it. What is checked is that the contract refuses the changed reply.

## Not covered

- Functions of libSystem, as `getpgid`: a call leaves the image.
- O3 and Quick code.
- `exit`.
- Any claim about what clang emits.
- Pointers, memory, callbacks, `errno`.
- How the objects are built: `HoldsProgram`, `CanLink` and `IsLinkedBody` are premises. No checked Mac build yet emits a
  call of a declared function.
- Termination. A run that reaches a call off the list is not a fair run here: nothing is said of it.
- Turns that move bytes by `write` or `read`, in the fair case.
- That macOS starts any process as `mac_both_premises` finds one.
