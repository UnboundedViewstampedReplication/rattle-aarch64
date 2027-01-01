# Declared C functions on a Mac

The Mac theorem of `macrun_theorem` for a program whose code without MIR is its declared C functions, taken at their
contracts: for every finite chain of Mac turns, what is seen is permitted by source runs in which each declared function
answers with its reply.

`mac_declared_built` is that theorem for a successful `--baseline` build. It does not cover what an ordinary
`rattle build` of a program with C functions writes (`link_mac_imports`: "No theorem covers this"), a dev
verdict (`build/specializing` ensures less), the quick generator or `-O3`, which macOS refuses with C
functions.

    bazel test --define=a64_logic=on --define=a64_assembler=on \
        //compiler/backend/aarch64/proofs/refinement/declared:declared_test

- `specs/Contracts.antt`: a reply, and the premise of `HoldsProgram` made from one assumption for each function.
- `specs/Theorem.antt`: the theorem.
- `specs/Built.antt`: what `admission.check` says of the adapters and C names gives each declared function's code.
- `specs/Linked.antt`: `mac_declared_built`. From what the build ensures (`HasPlainForm` of `aarch64/build`) come
  that the linker could lay the program out and that the image has that layout. Still premises, by name:
  the program is closed (`IsClosed`); the build's assembly is that of the given objects (`are_assembly`); the check
  said yes of them (`bound`); each declared id has a pair (`named`); each adapter's code runs as its reply says
  (`runs`, with the return address in `x30` at the `bl`); `IsPlain`; and the premises about the launch.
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
- In `mac_declared`, how the objects are built: `HoldsProgram`, `CanLink` and `IsLinkedBody` are premises.
  `mac_declared_built` has none of the three.
- That the command line gives its build the adapters and stubs that it checked: read from the driver, not proved.
- Termination. A run that reaches a call off the list is not a fair run here: nothing is said of it.
- Turns that move bytes by `write` or `read`, in the fair case.
- That macOS starts any process as `mac_both_premises` finds one.
