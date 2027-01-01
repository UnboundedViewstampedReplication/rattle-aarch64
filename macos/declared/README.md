# Declared C functions

A Mac program can call C functions that it declares in an `extern "C"` block. Each takes up to eight
integers or Booleans and gives one or none back. The compiler writes the usual
[adapter](../../rattle/compiler/backend/aarch64/adapters/README.md) for each call and binds it to the
C name, and prints the list of names that it assumed. The C function runs on the thread's pthread stack,
where the runtime's own C does, not on the program's. Refused: any other signature, a variadic or generic
function, an `extern "C" fn` pointer to one, a name of `main` or `rat_*`, an object that defines a name of the
runtime, two declarations of one C name whose adapters differ, a second thread, and `-O3`.

[declarations.rt](declarations.rt) is the list that the checks here use, [callee.c](callee.c) its C
side and [main.rt](main.rt) the program. `getpgid` is libSystem's.

```sh
python3 -B macos/declared/check.py --kit PREFIX [--base PREFIX]
```

`PREFIX` is a Mac compiler built from this checkout with the kit's linker, `bin/rattle-native`. The check
runs once with that linker and once on the same prefix without it, and says which linked each program.
It builds the program, runs it in a process
group of its own and compares what it prints, then tries what is refused. With `--base`, a compiler from
before this feature, it also requires `hello` to be the same file from both.
[`macos/bootstrap/build.py`](../bootstrap/build.py) builds such a program with Apple's tools, as the
kit's linker takes no C functions. With the C object in `RATTLE_OBJECTS` it links functions that are
not libSystem's.

## The adapters' words

```sh
python3 -B macos/declared/words.py PROGRAM...
```

finds in each program the adapter of each declared function, from the branch to its C name, and
compares every word with the listing in [words.py](words.py), written from what the adapter README
says of a call to C: mixed widths and Booleans included. It reports the first word that differs, and
changes one word of each adapter to show it. Of the two branches in an adapter only the instruction is
compared, as their distances are the link's. It is a test, not a proof.

## With a verdict

```sh
python3 -B macos/declared/verdict.py KIT [--cache DIR]
```

`KIT` has the hosted compiler built from this checkout. `rattle verdict --target aarch64-macos --axiom PATH`
checks the program of [assuming](assuming/src/main.rt) with the contracts of its C functions taken as axioms,
prints that the verdict is conditional and names them, and writes the Mac assembly of the same build, which
is linked as usual. The check also tries a false contract, which the verdict takes and the program
disproves when it runs, a body that is wrong under its own contracts and a second thread, and compares
the adapters of this program and the ordinary one.

The verdict says that the program's MIR keeps `main`'s contract if those contracts hold. Without
`--axiom`, a Mac verdict is refused.

A theorem, [`mac_declared_built`](../../rattle/compiler/backend/aarch64/proofs/refinement/declared/README.md),
takes what a successful `--baseline` build ensures of its image to the Mac's turns, under premises that
it names. It isn't about the assembly that the verdict writes, Apple's link or the C side. A dev verdict,
without `--baseline`, builds through `build/specializing` and isn't covered. An ordinary `build` of a
program with C functions isn't covered either: it says "No theorem covers this" of its link. `-O3` is
refused.

## What covers a build

```sh
python3 -B macos/declared/scope.py KIT [--cache DIR]
```

says of the program of [assuming](assuming/src/main.rt) what the compiler's verdict covers and which
declared names it assumes, then shows where that answer isn't given: smaller table space gets another
one; a second thread, a name of the runtime's, `-O3` and `--mir` get no verdict; a function that no object
has gets a verdict and no program ([scope](scope)). A program whose proof fails still builds without one,
and then only the assumed names are said.

Each Mac link with declared C functions also runs a proved
[check](../../rattle/compiler/backend/aarch64/admission/src/binding.rt): each declared function has its
adapter's code, which branches to its C name, the link defines that name, and the adapters of one name
have the same words.

No theorem is about a finished executable. `mac_declared_built`, above, is about the image of a
`--baseline` build.

## What a build admits

[admission](../../rattle/compiler/backend/aarch64/admission/src/lib.rt) has one
function over the declared names, the names used other than by their adapter's call, and the adapters
and branches. Its contract says that when it returns `Ok`, no declared name is `main`, `mmap`, `munmap` or
`pthread_create` or starts with `rat_`, none is used in another way, and each has an adapter and a branch.
`rattle-bazel test //compiler/backend/aarch64/admission:admission_test` proves it. The check also tries a
function pointer, `rat_*`, a missing object and an object that takes a runtime name. Trusted of the
driver: it hands the function the real lists, and it links what the function admitted.

`mmap`, `munmap` and `pthread_create` are the calls that the runtime wraps in barriers. The list isn't
proved complete for other C functions that map memory or start threads.

Limits: one thread and no `-O3`. No theorem covers the build, the adapters, the link or the program, and
a contract in the list is an assumption that nothing checks, here or against C. A library can't declare
C functions.
