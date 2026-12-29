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
| A sum that overflows, everything made again | `returns_byte`, `is_byte` and `meets_contract` |
| Another result, or another helper, the old data | `is_read` |
| Same result from another body, the old image | `is_the_generator's` |
| **Contract:** `result ≡ 43` | `meets_contract`, or `is_read` with the old data |
| A clause that isn't understood, a `requires`, or no `#[total]` | `is_read` |
| A true contract that isn't the source's | `is_read` |
| **Entry point:** another function, the old image | `is_the_generator's`, or `is_read` with the old data |
| No such function, or one that returns a `bool` | `is_read` |
| The header's entry one instruction later | `is_the_generator's` |
| **Image:** one bit of an instruction, or the image of another function | `is_the_generator's` |

Six versions are accepted, as they should be: nothing changed, another
comment, another body with its own image, one with a variable, a weaker true
clause, and the other function with its own image. So a source is refused for what it says and not
for being different.

## What stays open

- **Small programs only.** The checker runs the program for at most 4,096
  steps, and refuses statics, generic code, vectors, atomics and system
  calls. The example needs no memory. [DR07](../cases/README.md) has
  certificates for arithmetic, comparisons, variables and loops. `IsBound` itself
  doesn't have this limit.
- **The contract of the entry function only.** The certificate says nothing
  of the contracts of other functions. A clause compares numbers made of `result`,
  numerals, `+ - * %` with `≡ ≢ < ≤`, at most two joined by `×`.
- **Another compiler's file.** The image is the small generator's, not
  `rattle build`'s.
- **What is trusted.** AnTT, the models of Linux and the processor (see
  [DR03](../README.md#what-stays-open)), the reference front end as the
  meaning of the source, and the reader of clauses. `Readings` compares that
  reader with AnTT's own parser on 14 clauses, and has it refuse 14 others.

## How each process relates to the source

[Relation](theory/Relation.antt) states it for any bound file, and
[Runs](answer/Runs.antt) for the file of `answer.rt`. What is assumed is a host
that the claim covers, the launch that it makes of the file, and an allocator.
MIR is the language's semantics of the program.

`Runs.obligations` is the relation, field by field. It is the compiler's
[`RunsAs`](../../../rattle/compiler/backend/refinement/linux/specs/Executable.antt),
all seven fields, none left out or merged. Each is answered by a field of
`RunsWell`, which the checker proves for the file:

| Obligation in `RunsAs` | It says | Field of `RunsWell` |
| --- | --- | --- |
| `is_defined` | No run does anything that the model doesn't describe. | `is_defined` |
| `keeps_to_subset` | Each instruction is one that the model covers. | `keeps_to_subset` |
| `has_rights` | No instruction needs a page that isn't promised to its thread. | `has_rights` |
| `waits_for_return` | No thread uses a page that the kernel is still opening. | `waits_for_return` |
| `follows_table` | The system calls follow the descriptor table. | `follows_table` |
| `is_explained` | Each state that can be reached looks like MIR at some time. | `is_explained` |
| `is_allowed` | A fair run that nothing kills is one run of MIR. | `has_cause` |

`RunsWell` also has `keeps`, that no reachable state breaks the contract, and
`ends`.

**Every prefix, under any schedule, with or without a kill.** `Shown` names
what MIR shows at one time of one run: the status and the system calls, what
was asked of the kernel (mapped bytes, unmappings, new threads) and how often
it may have refused. `safe` says that the state has not crashed and keeps the
contract, whatever the scheduler did and even after a kill.

| The process | Theorem in `Runs` | Status in MIR's terms |
| --- | --- | --- |
| Killed by the world | `when_killed` | `running`: MIR has no kills |
| Ended by itself | `when_exited` | `exited 42`, or `overflowed` for want of stack |
| Not ended | `while_running` | `running` or `deadlocked` |

The first row isn't empty: `killed_before_its_exit` gives a process of this
file on the model's plain host that `SIGKILL` ends before it has run
([Killed](answer/Killed.antt)).

**A fair run that nothing kills.** `witness` is one run of MIR with one clock
that explains every time of the run. `never_goes_back` and `never_stops` say
that the clock is monotone and unbounded.

**Limits.**

- This is existence. The theorems hold under `∥ ∥₁`: no function hands out the
  run or the clock.
- A killed run has its prefixes only, with no single clock.
- Only for the programs that the certificate takes. The checker refuses
  statics, generic code, vectors, atomics and system calls, and programs that
  take more than 4,096 steps.
- The models of Linux and the processor are trusted.

`check.sh` checks these modules after the certificate. `altered.py` also makes
one statement false at a time, and the checker must refuse it: a clock that may
go back, a clock that may stop, a killed run claimed to have exited, and one
run of MIR for a run that needn't be fair.

## On ARM64 Linux

A [workflow](../../../.github/workflows/elf-launch.yml) writes the file from
the words in the proof and runs it 100 times on a GitHub machine. Each run
must end with status 42. On Linux 7.0.0-1020-azure all 100 did.

## The x86-64 relation and ours

`RunsAs` of x86-64 is not copied into this folder. [project.py](project.py)
makes it when the tree is made, from the compiler's own files
`refinement/linux/specs` and `refinement/x86/specs`. It changes only the two
names that they are imported by, to `Rattle.x86_linux` and `Rattle.x86_chip`,
and stops if either name is no longer there. So a change to the x86-64
statement is what the next check reads.

[Shared](theory/Shared.antt) writes the seven fields once, with no instruction
set in them: a `Machine` says what a process and a run are and what the five
facts about the machine say. [Original](theory/Original.antt) converts it to
x86-64's `RunsAs` and to ARM64's and back, and proves both round trips of
each. They hold field by field, so they show that the shared form loses
nothing. They don't show that the two machines behave alike, and nothing
carries a proof about one of them to the other.

[Compared](answer/Compared.antt) takes the obligations of `answer.rt` through
the shared form and back. `altered.py` then presents them as x86-64's, with
the same source and the same calls that may hang: once as they are, once
through `to_x86`. The checker refuses both. The host settings and the process
differ too, as they must, since their types are the machine's own.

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
