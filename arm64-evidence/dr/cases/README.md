# DR07. Certificates for arithmetic and branches

**Proved: for each of six small programs, every process that Linux makes of
its ARM64 image ends with the exit status that its postcondition names, or
stops for lack of room for its stack.** The images also ran on ARM64 Linux,
100 times each, and all six exit bytes were the proved ones.

| Case | The body of `main` | Proved | Ran |
| --- | --- | --- | --- |
| [literal](literal/literal.rt) | `42` | 42 | 42 |
| [branch](branch/branch.rt) | `if true { 42 } else { 19 }` | 42 | 42 |
| [helper](helper/helper.rt) | `if false { 13 } else { answer() }` | 42 | 42 |
| [product](product/product.rt) | `6u8 * 7u8` | 42 | 42 |
| [comparison](comparison/comparison.rt) | `if 4u8 < 8u8 { 31u8 + 6u8 } else { 9 }` | 37 | 37 |
| [local](local/local.rt) | `let x = 9u8; x * 4u8 - 3u8` | 33 | 33 |

These are the bodies of the peer's six claims `literal`, `branch`, `call`,
`answer`, `select` and `local` ([Droptops/rattle-arm64](https://github.com/Droptops/rattle-arm64/tree/e8df36ac/arm64/claims)
at `e8df36ac`), with the same postconditions and so the same six bytes. Ours
also promise to end, with `#[total]`.

[Exits](Exits.antt) says it in full for each case:

| Theorem | Statement |
| --- | --- |
| `promises_status` | The clause in the source means `result ≡ status`, where `status` is what the program returns in the language's semantics. |
| `starts_at_header_entry` | The process starts at the entry in the file's header. |
| `ends_with_status` | If it ends, and no signal from outside killed it, its status is that number, or it had no room for its stack. |
| `is_not_endless` | No fair run goes on forever. |

All six use the [certificate of DR06](../contract/README.md) as it is. Only
the data in the case's folder differs.

## What was new

The front end keeps each `let` variable, each parameter and the first operand
of `*`, `+`, `-` and `<` in memory. Linux decides where that memory is, so
one run of the program shows nothing of the others. DR06 covered only
programs without such memory.

[`by_running`](../contract/theory/Evaluated.antt) now covers them. The checker
runs the program once, for variables at places that it doesn't know. It
writes down everything that the program does with an address, and at the end
compares the list with what a right program does.
[Stored](../contract/theory/Stored.antt) proves that the machine's memory
follows this run, whatever addresses it picks, and
[Scripts](../contract/theory/Scripts.antt) that the run is the program's.

The front end also gives a type to `return`, `break` and `panic!()`, the type
`!`, which no source declares. [Front](../contract/theory/Front.antt) now adds
it to the program. Without it, no program with a `while` could return.

## What is refused

| Change | Refused at |
| --- | --- |
| A postcondition that is one too high, for each case | `meets_contract` |
| The image of another case, for each case | `is_the_generator's` |
| `8u8 < 4u8` in `comparison`, everything made again | `meets_contract` |
| `x * 40u8` in `local`, which overflows, everything made again | `returns_byte`, `is_byte` and `meets_contract` |

## What stays open

- **Other programs.** The certificate takes any source, but the checker runs
  it for at most 4,096 steps, and refuses statics, generic code, vectors,
  atomics and system calls. DR08 and DR09 need helpers with two inputs and
  loops. A trial with one of each was accepted, `larger(23, 42)` with 42 and
  Euclid's `gcd(252, 105)` with 21, but this folder has no certificate for
  them.
- **Inputs of `main`.** Each case is one closed program. Nothing here is about
  all inputs of a helper.
- **Another compiler's file**, and what is trusted: as in
  [DR06](../contract/README.md#what-stays-open).

## Run it

[check.sh](check.sh) needs Linux, a built `antt` and Python 3, and starts no
ARM64 program. It checks the six certificates, makes the images again and
compares them, and runs the changes above. In the folder that DR06's check
filled for the same commit it takes about two minutes, and in a fresh one
about eight. [checked.txt](checked.txt) is the output of a run.

```sh
ANTT=/path/to/antt arm64-evidence/dr/contract/check.sh OUT
ANTT=/path/to/antt arm64-evidence/dr/cases/check.sh OUT
```

[run.sh](run.sh) writes the images from the words in the proofs and runs them
on ARM64 Linux. A [workflow](../../../.github/workflows/elf-launch.yml) does
this on a GitHub machine. [ran.txt](ran.txt) is what it printed.
