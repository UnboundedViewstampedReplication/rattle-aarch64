# A loop too long to run

A program counts down from 2⁶⁴ − 1 to 0, counts the rounds in a byte and
returns that byte. At a billion rounds a second it takes 584 years. This
proves, without running it or following its rounds, that its ARM64 process
ends and that its exit status is 255.

The termination argument is a counter that falls by one in each round. It
bounds the steps that are left, so the proof is one induction and has the
same size for every count below 2⁶⁴. The process theorem of the small
generator, the one used for [`cat`](../../ARM64.md), then carries it to
the process.

| Module | What it proves |
| --- | --- |
| [Countdown](theory/Countdown.antt) | The program in Rattle's MIR, and what one round and the last test do, for any count. |
| [Exits](theory/Exits.antt) | `is_verified`: for every count below 2⁶⁴ the program returns `count % 256`, never panics, and no fair run of it goes on forever. |
| [Process](theory/Process.antt) | What such a verdict says of a Linux process, by the relation between a process and its exit: `is_not_endless`, `ends_as_the_loop`. |
| [Longest](theory/Longest.antt) | The ARM64 file for 2⁶⁴ − 1 rounds meets the claim, so every process that a valid launch of it starts has the two properties below. |

```
ends : ¬ ((time : ℕ) → (run.state time).status ≡ none)
ends_with_255 : … → now.status ≡ some code
    → ((snapshot now).status ≡ exited 255) ⊎ ((snapshot now).status ≡ overflowed)
```

[LongestPieces](theory/LongestPieces.antt) is that file, word for word:
135,168 bytes, SHA-256 `d403934b…f7d979`.
[LongestHints](theory/LongestHints.antt) says where the generator put each
part. The checker runs the generator again and compares every word, so
neither is trusted.

## Run it

This needs AArch64 Linux, a built `antt`, Python 3 and 9 GiB of memory. It
takes about ten minutes on four processors, and never runs the loop.

```sh
ANTT=/path/to/antt arm64-evidence/loop/check.sh OUT
```

[check.sh](check.sh) checks everything from an empty cache, writes the file
back from its words, and then runs [controls.sh](controls.sh). That alters
one thing at a time and requires a refusal at a named place: another
status, a counter that never falls, status 254 for the process, the file of
another count, and one bit of the file. [checked.txt](checked.txt) is the
output of a whole run.

The runtime's code is in the file. After a change to it or to the generator
the proof is refused until the file is made again, with
[make.sh](make.sh) and then [literal.py](literal.py).
[DR03](../dr/README.md) is about the same file, and names its digest.

`make.sh` makes the file for any count. As a test of the proof's
model, and not a part of the proof, the file for 1000 rounds was run on
Linux. It exits with 232, which is 1000 % 256.

## What it does not show

* It is about files that the small generator makes, not about what
  `rattle build` writes.
* `ends` says that a fair run can't go on forever. It gives no bound on the
  time. Fair means that the kernel keeps giving the thread its turns.
* `overflowed` stays possible: the process may stop with `SIGTRAP` when
  there is no room for its stack. A signal from outside may kill it.
* It holds for every launch and host that the model allows
  (`IsStart`, `IsHost`). No real launch of this file was checked against
  them. The [launch check](../launch/README.md) does that for `cat`.
* The process model orders memory as x86-64 does, has 4 KiB pages, and
  trusts the descriptions of the processor and of Linux. The program has
  one thread.
* The checker's own arithmetic on numbers, characters and strings is
  trusted.
