# A real launch against the process model

The process theorem for the archived `cat` speaks of every start state that
[`Loaded`](../../x86-model/x86-user/antt/X86User/Linux/Execve/Loaded.antt)
allows, with the [changes for AArch64](../../rattle/compiler/backend/aarch64/model/a64-linux/user/Linux/Execve/Loaded.antt.patch). Here one real start state is recorded and proved to be such a state.

[capture.py](capture.py) starts the program with a fixed path, five
arguments, four environment strings and fixed limits. It stops the process
at the end of `execve`, before its first instruction, and reads the
registers, the memory, the page map and the auxiliary vector from the
kernel. [emit.py](emit.py) writes them down as
[Observed.antt](theory/Observed.antt), and [Launch.antt](theory/Launch.antt)
puts them in the model's terms. The last lemma of
[Check.antt](theory/Check.antt) is

```
loaded : Loaded machine boot (Launch.file body) Launch.launch
```

It holds for any number of processors, any bytes of the file after its
456 bytes of headers, and any code and entry points of the vDSO.

| Part | What is proved | Lemmas |
| --- | --- | --- |
| Arguments and environment | The count, both pointer arrays and every byte of the strings are what `execve` was given. | `holdsArgs`, `holdsStrings` |
| Auxiliary vector | It describes this file, its place, the vDSO and the path. | `describes`, `path`, `hasVdso` |
| Registers | `pc` is the entry, `sp` is aligned at the argument count, all others and the flags are zero. | `registers`, `initial` |
| Pages | Each segment and the stack have their rights, and nothing else is mapped. | `segments`, `stackPages`, `only`, `stackRoom` |
| Initial memory | The segments show the file and then zeros, and unused frames hold zeros. | `segments`, `unusedBytes` |
| One thread | The machine has one thread and one address space, and no two pages share a frame. | `wellFormed` |

`emit.py` compares the program's memory with the file, byte for byte, and
requires zeros below `sp`, a single thread, the default personality and no
seccomp filter. These comparisons are ordinary Python and not proofs.

## Run it

This needs AArch64 Linux with 4 KiB pages, a built `antt`, and the `cat`
of [RESULTS.md](../../RESULTS.md) with SHA-256 `81762d7a…6ad5b3`. In a
container, pass `--security-opt seccomp=unconfined`. It takes a minute.

```sh
ANTT=/path/to/antt PROGRAM=/path/to/cat arm64-evidence/launch/check.sh OUT
```

[check.sh](check.sh) generates the model from this checkout. It checks the
recorded launch and then a new one, at other addresses, without a cache.
[controls.py](controls.py) alters one thing at a time in the new launch and
requires a refusal at the named place. [checked.txt](checked.txt) is the
output of a whole run: 55 declarations admitted and none refused for either
launch, and 30 altered launches refused. AnTT refuses 25 of them, and
`emit.py` refuses the other five. For the three with other page rights,
AnTT's refusal is that `grind` finds no proof. For the rest it is that the
two sides differ.

## What it does not show

* It is about the launches that were checked, on one kernel. It is not a
  proof that Linux always starts a program this way.
* The recorder, `emit.py`, `ptrace` and `/proc` are trusted.
* Linux does not show where its search for room began. `mmapBase` and
  `legacyBase` are inferred: values that fit exist, and these are such.
* The model grants no access to the vDSO's data and only reads of its code.
  Linux maps the first readable and the second executable. The proof uses
  the model's rights, and the data is not recorded.
* The kernel's settings, such as the stack guard gap, are the model's usual
  ones. They were not read from the kernel.
* The file's bytes after its headers are not in the proof. The launch is
  not joined to the archived theorem inside AnTT, only by the file's digest.
* 4 KiB pages, a static program without an interpreter, and ASLR left on.
