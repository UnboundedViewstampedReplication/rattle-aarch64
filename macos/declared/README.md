# Declared C functions

A Mac program can call C functions that it declares in an `extern "C"` block. Each takes up to eight
integers or Booleans and gives one or none back. The compiler writes the usual
[adapter](../../rattle/compiler/backend/aarch64/adapters/README.md) for each call and binds it to the
C name, and prints the list of names that it assumed. The C function runs on the thread's pthread stack,
where the runtime's own C does, not on the program's. Refused: any other signature, a variadic or generic
function, an `extern "C" fn` pointer to one, a name of `main` or `rat_*`, an object that defines a name of the
runtime, a second thread, and `-O3`.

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
compared, as their distances are the link's. There is no checked Mac build of a program with C
functions yet, so only the ordinary one can be given to it. It is a test, not a proof.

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
