# DR07 and DR09. Certificates for arithmetic, branches and loops

**Proved: for each of ten small programs, every process that Linux makes of
its ARM64 image ends with the exit status that its postcondition names, or
stops for lack of room for its stack.** The images also ran on ARM64 Linux,
100 times each, and all ten exit bytes were the proved ones.

| Case | The body of `main` | Proved | Ran |
| --- | --- | --- | --- |
| [literal](literal/literal.rt) | `42` | 42 | 42 |
| [branch](branch/branch.rt) | `if true { 42 } else { 19 }` | 42 | 42 |
| [helper](helper/helper.rt) | `if false { 13 } else { answer() }` | 42 | 42 |
| [product](product/product.rt) | `6u8 * 7u8` | 42 | 42 |
| [comparison](comparison/comparison.rt) | `if 4u8 < 8u8 { 31u8 + 6u8 } else { 9 }` | 37 | 37 |
| [local](local/local.rt) | `let x = 9u8; x * 4u8 - 3u8` | 33 | 33 |
| [gcd_252_105](gcd_252_105/gcd_252_105.rt) | `gcd(252, 105)`, Euclid's algorithm in three rounds | 21 | 21 |
| [gcd_119_34](gcd_119_34/gcd_119_34.rt) | `gcd(119, 34)`, in two rounds | 17 | 17 |
| [sum_to_10](sum_to_10/sum_to_10.rt) | `triangle(10)`, the sum of 1 to 10 in a loop | 55 | 55 |
| [sum_to_7](sum_to_7/sum_to_7.rt) | `triangle(7)` | 28 | 28 |

The first six are DR07 and the four with a `while` loop are DR09. They have
the bodies and helpers of the peer's claims `literal`, `branch`, `call`,
`answer`, `select`, `local`, `euclid`, `euclid_alt`, `triangular` and
`triangular_alt` ([Droptops/rattle-arm64](https://github.com/Droptops/rattle-arm64/tree/e8df36ac/arm64/claims)
at `e8df36ac`), with the same postconditions and so the same ten bytes. Ours
also promise to end, with `#[total]`.

[Exits](Exits.antt) says it in full for each case:

| Theorem | Statement |
| --- | --- |
| `promises_status` | The clause in the source means `result ≡ status`, where `status` is what the program returns in the language's semantics. |
| `starts_at_header_entry` | The process starts at the entry in the file's header. |
| `ends_with_status` | If it ends, and no signal from outside killed it, its status is that number, or it had no room for its stack. |
| `is_not_endless` | No fair run goes on forever. |

All ten use the [certificate of DR06](../contract/README.md) as it is. Only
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

The loops needed no new proof. The checker runs each one to its end, round by
round, so its certificate needs no loop invariant and shows that this loop
ends. It speaks only of the two numbers, or the one, that `main` passes.

## What is refused

| Change | Refused at |
| --- | --- |
| A postcondition that is one too high, for each case | `meets_contract` |
| The image of another case, for each case | `is_the_generator's` |
| `8u8 < 4u8` in `comparison`, everything made again | `meets_contract` |
| `x * 40u8` in `local`, which overflows, everything made again | `returns_byte`, `is_byte` and `meets_contract` |
| `i <= n` in `sum_to_10`, one round more, everything made again | `meets_contract` |
| `triangle(23)`, whose sum overflows in the loop, everything made again | `returns_byte`, `is_byte` and `meets_contract` |
| `while a != 0` in `gcd_252_105`, which divides by zero, everything made again | the same three |
| `i = i + 0` in `sum_to_7`, a loop that never ends, everything made again | the same three |

## What stays open

- **Other programs.** The certificate takes any source, but the checker runs
  it for at most 4,096 steps, and refuses statics, generic code, vectors,
  atomics and system calls. In a trial, a counting loop of 120 rounds was
  accepted and one of 250 refused, though it ends.
- **Other inputs.** Each case is one closed program. Nothing here is about all
  inputs of a helper, such as `gcd` or `triangle`.
- **Another compiler's file**, and what is trusted: as in
  [DR06](../contract/README.md#what-stays-open).

## Run it

### Try the executables

On ARM64 Linux with Bash, Python 3 and GNU coreutils, run this from the
repository root. Choose a temporary directory that permits execution.

```sh
out=$(mktemp -d)
bash arm64-evidence/dr/cases/run.sh "$out/cases" 1
```

Look for `PASS gcd_252_105`. That program exits with status 21 and prints
nothing. The script checks each image's digest and runs each of the ten
programs once. It exits with status 0 when all ten match. Omit the final
`1` for 100 runs per program. This step needs no AnTT installation.

### Check the certificates

[check.sh](check.sh) needs Linux, a built `antt` and Python 3, and starts no
ARM64 program. It checks the ten certificates, makes the images again and
compares them, and runs the changes above. In a fresh folder it takes
about ten minutes on four cores, and less in the folder that DR06's check
filled for the same commit. [checked.txt](checked.txt) is the output of a run.

```sh
ANTT=/path/to/antt arm64-evidence/dr/contract/check.sh OUT
ANTT=/path/to/antt arm64-evidence/dr/cases/check.sh OUT
```

[run.sh](run.sh) writes the images from the words in the proofs and runs them
on ARM64 Linux. A [workflow](../../../.github/workflows/elf-launch.yml) does
this on a GitHub machine. [ran.txt](ran.txt) is what it printed.
