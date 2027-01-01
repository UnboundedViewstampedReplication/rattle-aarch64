# DR08. Both arms of a helper with two inputs

**Proved for two programs, one for each arm of the helper `larger`: every
process that Linux makes of the ARM64 image ends with the larger of the two
numbers, or stops for lack of room for its stack. And in each program the
helper keeps its own contract, `result ≡ max a b`, for all 65,536 pairs of
inputs.** The images also ran on ARM64 Linux, 100 times each, and both exit
bytes were the proved ones.

```rust
#[total]
fn larger(a: u8, b: u8) -> u8
    ensures { result ≡ max a b }
{
    if a < b { b } else { a }
}
```

| Case | The body of `main` | Arm | Proved | Ran |
| --- | --- | --- | --- | --- |
| [then](then/then.rt) | `larger(23, 42)` | `{ b }` | 42 | 42 |
| [else](else/else.rt) | `larger(83, 17)` | `{ a }` | 83 | 83 |

These are the calls of the peer's claims `larger` and `larger_alt`
([Droptops/rattle-arm64](https://github.com/Droptops/rattle-arm64/tree/e8df36ac/arm64/claims)
at `e8df36ac`), with the same two bytes. There the helper has no contract of
its own, and each proof is about one call.

## Two theorems for each source

| Theorem | What it is about |
| --- | --- |
| `is_bound`, the [certificate](../contract/README.md) | The source's bytes, the clause of `main`, and the bytes of the image. [Exits](../cases/Exits.antt) says it in full, as for the [ten cases](../cases/README.md). |
| [`is_kept`](Arms.antt) | The source's bytes and the clause of `larger`, for any two inputs. |

[`IsKept`](Helper.antt) is the second statement. The checker reads the
helper's clause from the syntax tree of the same source. Then it takes the
program of that source with a `main` that only calls the helper with `a` and
`b`. For any `a` and `b` below 256 this program is well typed, asks nothing
of the system, never panics, ends, and returns a number that meets the
clause. This is the guarantee that a certificate gives for its one call,
without the image.

[Arms](Arms.antt) proves it. The checker runs the program without knowing the
two numbers, once with `a < b` and once without. So each arm is run for all
the pairs that take it.

## Why the certificates aren't enough

A certificate says nothing of the arm that its call doesn't take.
[arms.py](arms.py) breaks one arm at a time and makes everything else again:

| Change | Certificate of `then` | Certificate of `else` | The helper's contract, in both |
| --- | --- | --- | --- |
| `else { b }` | accepted | refused at `meets_contract` | refused at `else_arm` |
| `if a < b { a }` | refused at `meets_contract` | accepted | refused at `then_arm` |

It also makes these changes, each in one of the two sources or in both:

| Change | Refused at |
| --- | --- |
| `b < a`, which gives the smaller number | `meets_contract`, `then_arm` and `else_arm` |
| The false clause `result ≡ max a a` on the helper | `is_helper`, or `meets_contract` with the same clause in the proof |
| A clause that isn't understood, a `requires`, or no `#[total]` on the helper | `is_helper` |
| A postcondition of `main` that is one too high | `meets_contract` of the certificate |
| The image of the other call | `is_the_generator's` |

Other names for the inputs are accepted, as they should be.

## What stays open

- **All inputs, but not on ARM64.** `is_kept` is about the program in the
  language's semantics. Only the two calls above have an image and a theorem
  about its processes.
- **Other callers.** `is_kept` has a `main` that only calls the helper. No
  theorem here carries it to a call from the middle of another program.
- **Other helpers.** The reader takes helpers from two `u8` to a `u8` with one
  `ensures`, made of the inputs, `result`, `max`, `≡` and `≤`. The proof lists
  the facts about the inputs in the order in which this body needs them, so
  another body needs another list, even a correct one.
- **Another compiler's file**, and what is trusted: as in
  [DR06](../contract/README.md#what-stays-open). The reader of the helper's
  clause is trusted too. `own_clause` compares it with AnTT's own parser on
  this clause.

## Run it

This needs Linux, a built `antt` and Python 3, and starts no ARM64 program. In
the folder that [DR06's check](../contract/check.sh) filled for the same
commit it takes about two minutes, and in a fresh one about eight.
[checked.txt](checked.txt) is the output of a run.

```sh
ANTT=/path/to/antt arm64-evidence/dr/cases/check.sh OUT larger/arms.py
```

On ARM64 Linux, this writes the two images from the words in the proofs and
runs them. A [workflow](../../../.github/workflows/elf-launch.yml) does it on
a GitHub machine. [ran.txt](ran.txt) is what it printed.

```sh
arm64-evidence/dr/cases/run.sh OUT 100 arm64-evidence/dr/larger
```
