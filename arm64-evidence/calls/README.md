# Nested integer calls, for every pair of arguments

[main.rt](main.rt) has four functions that call each other on `u64`
arguments: `bill` calls `discount`, that calls `excess`, and that calls
`smaller`. The compiler wrote the machine code. The theorem here is about
the words of that file, in the
[A64 model](../../rattle/compiler/backend/aarch64/model/a64) of this
repository. The statement is in [Statement.antt](src/Statement.antt), with
the words it speaks of in [Text.antt](src/Text.antt) and what a run is in
[Machine.antt](src/Machine.antt):

```
nested_calls : Ready base low s
    → (t : State) × Run low (low + 544) 129 s t × Returned base low s t × Nested base low s t
```

The run starts at the `bl` in `main` that calls `bill`, and ends at the
instruction after it. It holds for any two words in `x0` and `x1`, any load
address that is a multiple of 4, any place of the stack and any contents of
the other registers and of memory. `Ready` asks that the words are in memory,
that `sp` is a multiple of 16 below 2⁶³, and that the 544 bytes under it are
not below the stack's limit in `x27` and not in the image.

| Part | What is proved | Where |
| --- | --- | --- |
| Result | `x9` is `bill x0 x1`, on both sides of the branch in `smaller`. | `Returned.result` |
| Stack | The run needs 544 bytes below `sp`. Every load and store of the run is inside them, and `sp` ends where it was. | `Run`, `Returned` |
| The rest | All other memory is as before, and so are all registers but `x2`, `x3`, `x9`, `x16`, `x30` and the flags. | `Returned` |
| No trap | There are 129 steps. Each fetches its word from memory, and none faults or panics. | `Run` |
| Each call | Every function is entered at its first instruction with the two arguments and the right return address, and leaves with its own result. 544, 400, 272 and 128 bytes are left at the four entries. | `Nested` |
| Call instructions | The words at the four call sites are `bl`, and go to those functions. | `main_calls_bill` and the three after it |

[Example.antt](src/Example.antt) gives a state that meets `Ready`, so the
theorem is not empty. From it, `main`'s call `bill(9, 5)` gives 7, which is
also the exit status of the program.

The proof runs the code once with symbols for the numbers and addresses
([Symbolic.antt](src/Symbolic.antt)). [Runs.antt](src/Runs.antt) proves that
such a run is a run of the model.

## Run it

This takes a built `antt`. The first run also generates the model's mounts
in `rattle/build`, which takes a minute.

```sh
ANTT=/path/to/antt arm64-evidence/calls/check.sh
```

On ARM64 Linux, with a built compiler, compile the example too. The check
then compares its words with [Text.antt](src/Text.antt) and runs the altered
programs.

```sh
RATTLE=/path/to/rattle arm64-evidence/calls/build.sh /tmp/calls
ANTT=/path/to/antt arm64-evidence/calls/check.sh /tmp/calls
```

[check.txt](check.txt) is the output of that: 203 declarations admitted and
none refused, with no cache and no axiom.

## Altered calls are refused

[controls.py](controls.py) sends one `bl` at a time to another place, in the
words and in the file. The proof is refused each time.

| Altered | Exit of the altered program |
| --- | --- |
| `main` calls `discount` for `bill` | 2 |
| `bill` calls `excess` for `discount` | 5 |
| `discount` calls `smaller` for `excess` | 7, as if nothing were wrong |
| `excess` calls the second instruction of `smaller` | `SIGSEGV` |

The third shows what a test with one pair of arguments misses. With 528
bytes of stack for 544, or a third for a half in the formula, the proof is
refused as well. A refusal says that this proof fails, not that the altered
statement was proved false.

## What it does not show

* It is about these four functions as this compiler wrote them with
  `--fuel 0`. By default the compiler inlines them and computes the result.
  It says nothing of other programs, nor that the compiler is correct.
* The formula in [Statement.antt](src/Statement.antt) was written by hand
  from `main.rt`. No proof connects it to the source or to the compiler's
  intermediate program.
* The run begins at the call. That the kernel loads the file as `Ready` says
  and that `main` is reached, and the exit after it, are not proved here.
* The A64 model, [words.py](words.py), that reads the file, and AnTT with its
  arithmetic in ordinary code are trusted. The model has one thread, and
  memory with no rights and no caches.
