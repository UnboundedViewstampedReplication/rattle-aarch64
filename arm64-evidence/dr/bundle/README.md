# DR12. Permission and refusal cases

**The peer's two sets of 14 cases are here with the same classes and counts:
14 on what instructions may do, 3 allowed and 11 refused, and 14 end-to-end
refusals. Beside them, 7 bundles with a stale or broken version, 18 images
with bad rights and 30 invalid inputs were refused. None left a bundle, and
none was run.**

The peer is [Droptops/rattle-arm64](https://github.com/Droptops/rattle-arm64/tree/e8df36ac/arm64/tests)
at `e8df36ac`, with its `rights.sh` and `negative.py`.

## The rights of instructions

[Rights](rights/Rights.antt) runs a few instruction words from a process's
first registers, on the A64 model that the theorems about Linux processes
use. It stops at the first one that has no right to what it does.
[Cases](rights/Cases.antt) proves the 14 verdicts, for every address of the
code and of the stack, and whatever is in memory:

| Case | The peer's name | Verdict |
| --- | --- | --- |
| `return42` | `return42` | exits with 42 |
| `top_byte` | `top_byte` | exits with 0 |
| `top_word` | `top_word` | exits with 0 |
| `no_code` | `bad_fetch` | no instruction there |
| `jump_off_code` | `jump_off_text` | no instruction there |
| `wrong_call` | `bad_syscall` | another system call than the exit |
| `no_exit` | `fallthrough` | no instruction there |
| `no_frame` | `unallocated_stack` | outside the stack that it took |
| `misaligned_pointer` | `misaligned_sp` | the stack pointer isn't a multiple of 16 |
| `past_frame` | `past_frame` | outside the stack that it took |
| `unwritten` | `uninitialized` | reads what it hasn't written |
| `no_caller` | `no_return_address` | no instruction there |
| `privileged` | `privileged` | not an instruction for programs |
| `too_wide` | `wrong_word_width` | more than 32 bits |

[Granted](rights/Granted.antt) says what the three allowed ones mean. Take
any closed file with these words at its entry, and any valid launch with
64 KiB of stack. Linux then grants every byte that the audit saw read or
written, and a thread at each of the instructions runs exactly the word in
the file.

Two things differ from the peer. Our programs end with `exit_group`, call 94,
so for us `exit`, call 93, is the wrong call. The peer has it the other way
round. And 42 goes to `x0` instead of `w0`, since our model has no 32-bit
`movz`.

The audit is stricter than Linux. A real process could store below a stack
pointer that it never moved, or read a byte that it never wrote.

## The bundles

[bundle.py](bundle.py) builds, checks and runs a bundle: the source, the
ARM64 file, the four modules of data for the
[certificate of DR06](../contract/README.md), a report and a log. It is the
part of DR10 that these cases need, for a `#[total] fn main() -> u8` whose
only clause is `ensures { result ≡ N }`.

`check` believes nothing in the bundle. It writes the proof's data again from
the source and the program, has AnTT check the certificate and the
[theorems of DR07](../cases/Exits.antt), and then compares all other files
with its own. `run` does the same first, and then runs a private copy of the
bytes that it checked.

A bundle names the version that it was made for. That is a digest of every
module that the certificate can rest on, the checker's sources and the
scripts, so a change to any of them makes older bundles stale.

## What is refused

[refuse.py](refuse.py) expects a named reason for each row, and exit status 1.
No refusal may print `PASS`, change a file, leave one behind, or start the
program. The peer's 14, in its order:

| Case | Refused because |
| --- | --- |
| Wrong contract, `result ≡ 43` | AnTT: `meets_contract` |
| The contract is in a comment | `main` has no `ensures` |
| The contract is on a helper | `main` has no `ensures` |
| One more clause, `requires { true }` | The front end takes one `ensures` only |
| No contract | `main` has no `ensures` |
| `result ≡ 256` | AnTT: `meets_contract` |
| A true claim that the proof can't reach, a loop of 250 rounds | AnTT: `returns_byte` |
| Another source is asked for | The bundle is about another source |
| The output is there already | It is left as it was |
| Another entry in the ELF header | AnTT: `is_the_generator's`, `starts_with_headers` |
| `mov` of 42 becomes 43 | AnTT: `is_the_generator's` |
| The source's body becomes 43 | AnTT: `is_the_generator's`, `meets_contract` |
| Changed proof | Not the proof that `check` writes |
| Changed report | Not the report that `check` writes |

**Stale versions.** One theory is made with a mistake: it reads the digits of
a clause to base nine. It accepts `result ≡ 46` for a program that returns 42,
and its bundle passes its own check. Today's check refuses that bundle by its
version. With today's version written into the report, or with the whole
bundle made again to fit, AnTT refuses it at `meets_contract`.

**Bad rights.** Eight images have other rights or another entry in their
headers, such as code that can be written or a stack that can be run. Ten
have the words of a refused case at their entry. The eleventh has a word that
no file can hold. The proof's data and the report are made again to fit each
image, so only AnTT is left to refuse it.

**Invalid input.** Sources that are empty, broken, too long or outside what
is covered; programs that are cut, random or for another processor; reports
that aren't reports; missing and additional files, links and pipes.

[checked.txt](checked.txt) is the output of a run. The rows also notice a
weaker tool. In a trial by hand, a `bundle.py` that didn't ask AnTT let the
images with bad rights through, one that compared nothing let the changed
proof and report through, and `refuse.py` failed each time.

## What stays open

- **Why an image is refused.** The certificate accepts only the file that the
  proved generator makes. Images with bad rights are refused because they are
  other files. That an accepted file has its rights in every run is part of
  DR06's theorem. The audit of the 14 cases isn't used for bundles.
- **Later instructions.** `Granted` is about each state that the audit
  reaches. That a process goes through the same states is proved in general
  only for the first of them.
- **ARM64 hardware.** This check ran on x86 Linux. A script that notes what it
  was given stood for the processor, and got the good program once. That
  program is the image of `literal` in DR07, byte for byte, which ran 100
  times on ARM64 Linux with status 42.
- **The rest of DR10.** A bundle isn't signed. It says nothing about who made
  it.
- **Trusted:** AnTT with its native numbers and texts, and its cache in the
  output folder, the models of Linux and the processor, the reference front
  end's reading of the source, and `bundle.py`.

## Run it

[check.sh](check.sh) needs Linux, a built `antt` and Python 3, and starts no
ARM64 program. A run in a fresh folder took 14 minutes on four x86 cores, about
five of them for the refusals. In the folder that DR06's check filled for the
same commit, only the refusals take long.

```sh
ANTT=/path/to/antt arm64-evidence/dr/bundle/check.sh OUT
```
