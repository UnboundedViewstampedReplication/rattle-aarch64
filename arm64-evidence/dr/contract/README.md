# DR06. The source's postcondition holds of the checked image

**Proved: one theorem about four things: the bytes of a source file, the
name of its entry function, the postcondition written there, and the bytes of
an ARM64 ELF file. Every process that Linux makes of this file ends with a
status that meets this postcondition, or stops for lack of room for its
stack.** With a changed source, contract, entry point or image, the checker
refuses the certificate.

The example is [answer.rt](answer/answer.rt), with the entry `main`:

```rust
#[total]
fn main() -> u8
    ensures { result ≡ 42 }
```

[Answer](answer/Answer.antt) says what follows for its file, for every valid
launch, load address, argument and environment:

| Theorem | Statement |
| --- | --- |
| `promises_42` | The clause in the source means `result ≡ 42`. |
| `starts_at_header_entry` | The process starts at the entry in the file's header, with the file's own bytes and rights in memory ([DR03](../README.md)). |
| `ends_with_42` | If it ends, and no signal from outside killed it, its status is 42, or it had no room for its stack. |
| `is_not_endless` | No fair run goes on forever, as `#[total]` says. |

## How the parts are joined

[`IsBound source entry file`](theory/Bound.antt) is the statement. No hash or
compiler output stands between the source and the file:

| Part | What the checker does |
| --- | --- |
| Source | `is_read`: it runs Rattle's [reference front end](../../../rattle/reference) on the source's bytes and gets the program. |
| Contract | The same step reads the clauses and marks of the entry function from the syntax tree ([Contract](theory/Contract.antt)). Whatever it doesn't understand, it refuses. |
| Entry point | The same step looks the name up. The proof about the file is about this function, and `is_closed` ties the header's entry to the process. |
| Image | `meets_claim`: it runs the proved [small generator](../../../rattle/bootstrap/proof) on this program and compares the result with the file, byte by byte. |

`one_program` adds that one source and one entry name have only one program
and contract, whatever the file.

[Certificate](theory/Certificate.antt) proves `IsBound`. Its text is the same
for every program, and only its [data](answer) changes. It runs the program in
the language's semantics, and [`by_running`](theory/Evaluated.antt) turns the
result into a proof about every run.

## What is refused

[altered.py](altered.py) changes one thing at a time and names the equation
that must fail. Where it can, it makes the rest of the data again, so that
only the change itself can be refused.

| Change | Refused at |
| --- | --- |
| **Source:** another result, everything made again | `meets_contract` |
| Another result, or another helper, the old data | `is_read` |
| Same result from another body, the old image | `is_the_generator's` |
| **Contract:** `result ≡ 43` | `meets_contract`, or `is_read` with the old data |
| A clause that isn't understood, a `requires`, or no `#[total]` | `is_read` |
| A true contract that isn't the source's | `is_read` |
| **Entry point:** another function, the old image | `is_the_generator's`, or `is_read` with the old data |
| No such function, or one that returns a `bool` | `is_read` |
| The header's entry one instruction later | `is_the_generator's` |
| **Image:** one bit of an instruction, or the image of another function | `is_the_generator's` |

Five versions are accepted, as they should be: nothing changed, another
comment, another body with its own image, a weaker true clause, and the other
function with its own image. So a source is refused for what it says and not
for being different.

## What stays open

- **Small programs only.** `by_running` covers programs that take no input
  and store nothing: literals, calls without arguments, `!`, `if`, `&&` and
  `loop`. The front end gives storage to each `let`, parameter, `match` and
  first operand of `+` or `<`. The checker refuses the certificate for those,
  even if the contract is true. DR07, DR08 and DR09 need them, and so need
  `by_running` for a program with memory. `IsBound` itself doesn't have this
  limit.
- **The contract of the entry function only.** The certificate says nothing
  of the contracts of other functions. A clause compares numbers made of `result`,
  numerals, `+ - * %` with `≡ ≢ < ≤`, at most two joined by `×`.
- **Another compiler's file.** The image is the small generator's, not
  `rattle build`'s.
- **What is trusted.** AnTT, the models of Linux and the processor (see
  [DR03](../README.md#what-stays-open)), the reference front end as the
  meaning of the source, and the reader of clauses. `Readings` compares that
  reader with AnTT's own parser on 14 clauses, and has it refuse 14 others.

DR05 has no work of its own here. DR06 needed one part of it, that the model's
steps explain each run, and the process theorem for the small generator's
files already gives that (`RunsWell`).

## On ARM64 Linux

A [workflow](../../../.github/workflows/elf-launch.yml) writes the file from
the words in the proof and runs it 100 times on a GitHub machine. Each run
must end with status 42. On Linux 7.0.0-1020-azure all 100 did.

## Run it

This needs Linux, a built `antt` and Python 3. It takes about seven
minutes on four cores, and starts no ARM64 program.

```sh
ANTT=/path/to/antt arm64-evidence/dr/contract/check.sh OUT
```

[check.sh](check.sh) checks everything from an empty cache, makes the image
again and compares it, and then runs the changes. [checked.txt](checked.txt)
is the output of a whole run. To make a certificate for another source,
[make.sh](make.sh) writes its data and its image.
