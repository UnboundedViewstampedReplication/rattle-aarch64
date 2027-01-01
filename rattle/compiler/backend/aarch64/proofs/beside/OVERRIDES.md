# What differs from `build/beside`

- `specs/Beside.antt`: `IsCompiledBeside.if_closed` also takes `IsPlain` of the program. AArch64's theorem
  says nothing of a program that makes a call which the runtime's routine translates into another one.
- `specs/Lemmas.antt`: `is_built_alone` passes that premise on to `IsBuiltFrom.meets`.

The code is x86-64's (`src/lib.rt` is a link to it), and so are the proofs.
