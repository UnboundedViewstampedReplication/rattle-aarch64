# Feature checks in both backends

[features.py](features.py) compiles nine programs with Rattle's baseline
generator and with its optimizer, runs them natively on a Mac and compares
every answer with rustc's. It also gives both modes 14 programs that Rattle has
to refuse, and compares the reasons with recorded ones. All builds are
**unproved**.

xymoxy/rattle has [native
checks](https://github.com/xymoxy/rattle/blob/35ec6e7190974e0bff0e7839f638e1b4d9e02a2b/rattle/bootstrap/macos/check_native.py)
of the same areas in two modes, with numbers written into each test. The
programs here are our own, and their reference is another compiler.

Run from the repository root on Apple Silicon with Python 3.11 or later, the
Xcode command line tools and rustc. Use a trusted native [hosted
compiler](../hosted/ARCHIVE.md) with the library sources from the same
installation, and a new output file. With the Homebrew package that is

```sh
kit="$(brew --prefix rattle-arm64)/libexec"
python3 -B macos/features/test_features.py
python3 -B macos/features/features.py "$kit/bin/rattle-host" \
  --library "$kit/share/rattle/library" -o "$PWD/features.json"
```

`test_features.py` needs no Rattle compiler. It checks the programs, the
references and the recorded run.

## Levels

| Level | Flags | Library |
|---|---|---|
| baseline | `--baseline` | at the same level |
| dev | none, the default | at the same level |
| o3 | `-O3 --no-fallback` | at the same level |
| whole | `-O3 --whole-program --no-fallback` | optimized with the program as one |

## Programs

Each takes a number and has to print what rustc's program prints for 0, 1, 2, 7
and 1000, with nothing on stderr and exit status 0.

| Program | What it covers |
|---|---|
| [dispatch](programs/dispatch.rs) | 10 methods of a diamond of traits, on 6 types, by a generic bound, by the `dyn`, by one upcast, by one trait at a time, and by an upcast in generic code. `&mut`, `Box`, `Rc` and `Arc` across a thread, drops through a table, a `Box<dyn>` as a type argument. |
| [generics](programs/generics.rs) | Associated types and constants, default methods, blanket impls, const generics, operators, closures, function pointers and iterators, with values of many sizes |
| [hidden](programs/hidden.rs) | What Rust lacks: generic methods through a `dyn`, and types that nest without an end. rustc gets [an `enum`](programs/hidden.twin) in place of the `dyn`. |
| [arithmetic](programs/arithmetic.rs) | Checked, wrapping, saturating and overflowing operations at the ends of each type's range |
| [casts](programs/casts.rs) | `as` between every two numeric types, at the ends of both ranges |
| [registers](programs/registers.rs) | More live values than registers, across calls and loops, and arguments and results of every shape |
| [stack](programs/stack.rs) | Frames up to 1 MiB, alignment up to 1024, and deep recursion on the main thread and others |
| [target](programs/target.rs) | What `cfg` and the library say of the target. The expected answers are in `features.py`, since rustc has another target. |
| [workarounds](programs/workarounds.rs) | What to write in place of each valid program in `refused/`, so each refusal is about the one thing that it shows |

An answer in `dispatch` is `type * 10000 + method * 100 + state`, so a wrong
impl, a wrong method and a wrong object all show.

The machine code has to show that the calls are real. Each of ten functions
that get an object of an unknown type must have as many `blr` instructions as
its source has calls through a table. The generic ones must have one shared copy
in baseline, which finds the methods in a table, and six copies in O3, one for
each type. So the two modes don't dispatch by the same code.

## Refused programs

Each has to fail in both modes with exit status 1, the reason in its `.stderr`
file and no output file. Baseline reads the source in one step (`object
--baseline`). O3 reads bodies that another step makes first (`bodies`), and it
is that step which refuses.

| Program | Valid Rust | Reason |
|---|---|---|
| impl_for_dyn | yes | not supported yet: an impl of a trait for a `dyn` |
| dyn_argument, dyn_size | yes | a type parameter can't be a `dyn`, even with `?Sized` |
| several_arguments | yes | calls of a trait that a `dyn` has at several arguments aren't supported yet |
| many_traits | yes | not supported yet: a `dyn` with more than 16 traits. It shows where one is made or upcast. A call through one passes. |
| overlay | yes | unions aren't supported yet |
| packed | yes | not supported yet: this `repr` |
| weak_upcast, two_routes, function_number | yes | only a type error, `expected ..., found ...`, which doesn't say that Rust allows it |
| another_target | | this crate doesn't support `aarch64-linux` |
| not_above, longer, used_again | no | a type, a lifetime and a move error, in upcasts that rustc refuses too |

Both modes also refuse `--target x86_64-linux`, an unknown target, and
`aarch64-macos` for a single object.

[system_call](refused/system_call.rs) compiles, and calls a Linux feature that
the Mac has no answer to. At each level it has to stop there with status 125 and
the call's number.

## Recorded run

[results.json](results.json) is one complete run on an Apple M2 Max with macOS
27.3 and rustc 1.100.1. The compiler was built from this repository's sources of
2026-12-27, whose code generators are those of the commit that added this
check. The library is the repository's. It took 12 minutes on a busy machine.
The published 0.3.0 compiler with its own library passes too, with the same
refusals and the same functions left to the baseline generator.

| | Result |
|---|---|
| Programs | 9 at 4 levels, all equal to the expected answers on the five inputs |
| Calls through tables | the same number at every level in each of the ten functions, as many as in the source |
| Generic functions of `dispatch` | one copy each in baseline, six in dev, o3 and whole |
| Refused programs | 14 of 14, with the same text in both modes. rustc accepts ten of them and refuses three. |
| Refused targets | 3 of 3 in both modes |
| Missing system call | status 125 and its number at 4 of 4 levels |
| Signatures and X18 | valid for all 36 programs, and no instruction names X18, by the [smoke check](../smoke/README.md)'s scan |

## What falls short

* **Strict O3 isn't O3 alone.** `--no-fallback` lets the compiler leave single
  functions to the baseline generator, and names them in its notes. In these
  programs that is the small function of every upcast between two `dyn`, and
  every function that calls a `self: Box<Self>` method through a `dyn`. So for
  those two, both modes test the baseline generator's code. The driver
  fails if O3 leaves out any other function.
* **`std::env::consts::ARCH` is `x86_64`** in a program for ARM64, at every
  level, while `cfg` is right. It is a [known
  gap](../../rattle/bootstrap/backend-aarch64/README.md#not-yet) of the library.
  `features.py` expects the wrong answer, so a correction shows here.
* Three refusals of valid Rust are plain type errors. They are recorded as they
  are, and don't tell the user that a feature is missing.
* Programs that have to panic or trap aren't here. All programs run to their
  end, apart from the one with the missing system call.
* The digests of the programs differ from run to run, since each file has the
  path of its sources, and that is a new temporary folder each time.
* The inputs are finite and no theorem covers these programs.
