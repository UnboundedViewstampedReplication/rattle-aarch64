# DR03. Exact loading of a closed ELF file

**Proved: whatever valid launch ARM64 Linux makes of a closed ELF file, the
process first runs the file's own instruction at the file's entry. Every
segment has the file's bytes and exactly the rights that the file asks for.
The stack can be read and written, but not run.** This holds for any address
that Linux picks, any arguments and any environment. Linux and the processor
are the models that the process theorem for [`cat`](../../ARM64.md) uses.

A file is [closed](src/Closed.antt) if it parses, names no dynamic linker,
asks for no running stack and for no page that is both written and run, can
be read in every segment, and has a whole, aligned instruction at its entry
in a segment that may run. Every file with the compiler's own ELF header is
closed, if its entry is a multiple of 4 in its text.

## What is proved

[`LoadsExactly`](src/Closed.antt) lists what holds of the process:

| Field | Statement |
| --- | --- |
| `starts_at_entry` | The program counter is the load address plus the entry in the header. |
| `runs_entry`, `can_run_entry` | Six undisturbed steps after the launch, the processor is about to run the word that the file has at its entry, and no other. There is such a run. |
| `runs_code` | The same holds of every other instruction in the file, for any registers, once the thread is there. |
| `has_contents` | Each page of each segment has the file's bytes, and zeros after the file's part. The process reaches them by every access that the segment allows. |
| `keeps_rights` | Any other access to a segment gets a page fault: a write to code, or a fetch from data. |
| `never_runs_written` | No address can be both written and run, in the file or outside it. |
| `has_stack`, `stack_is_ready` | The stack pointer is in the stack and a multiple of 16. At least the space that the kernel promises lies below it. |
| `may_use_stack` | Each mapped byte of the stack can be read and written. |
| `never_runs_stack` | Fetching from the stack gets a page fault. |
| `stack_is_apart` | No write to the stack reaches a byte of the file's segments. |

These theorems carry it from the header to the process:

| Theorem | Statement |
| --- | --- |
| [Canonical.is_closed](src/Canonical.antt) | A file that starts with the compiler's `headers_with bounds entry sections` is closed. `at_its_address`: each instruction of its text is at its own address in the file. |
| [Closed.always_exact](src/Closed.antt) | Every state that the model's `Loaded` allows for a closed file is `LoadsExactly`. |
| [Closed.can_be_launched](src/Closed.antt) | For every valid launch there is such a state, so the theorem is not about nothing. |
| [Linked.runs_item, runs_start](src/Linked.antt) | For any program that the compiler's linker theorem places in a process: a thread at an instruction of a function runs the relocated word that the compiler emitted, and the process starts with the first word of `Runtime Start`. |
| [Fetching.runs_only, never_runs](src/Fetching.antt) | The two facts about the processor behind it, for any kernel and one thread. |

"Undisturbed" lets the rest of the machine do anything that shows no event,
in any order: fetch code early, forget it, or let a waiting store land. It
leaves out interrupts and page faults, which put the instruction off.

## A real file

[LoopFile](src/LoopFile.antt) is about the [long loop](../loop/README.md),
an ELF file of 135,168 bytes that Rattle's small generator wrote. All its
bytes are in the proof.

- `canonical`: its first 456 bytes are the compiler's header, with the entry
  at `0x10000`.
- `starts_with_mov`: every process of it starts with `0x910003f3`, which is
  `mov x19, sp`.
- `starts`: Linux as it is usually built can start it.

[Recorded](src/Recorded.antt) is about one real launch of this file, on
Linux 7.0.0-1020-azure on a Neoverse V3. [capture.py](../launch/capture.py)
stopped it before its first instruction, and [the check of such
records](../launch/README.md) accepts it. `is_exact` proves `LoadsExactly` of
the recorded process.

## On ARM64 Linux

[native/launch.py](native/launch.py) starts the file 50 times, at 50
addresses. Each time it compares the entry, all bytes and rights with the
file and runs the first instruction. It then lets the process read, write
and run at both ends of each segment and of the stack. All agree with the
theorem. For eight altered files something in the table fails:

| Change | On Linux |
| --- | --- |
| Code not executable, or entry in the data | `SIGSEGV` at the entry |
| Entry between two instructions | `SIGBUS` at the entry |
| Code also writable, or stack executable | it starts, with pages that can be written and run |
| Another first instruction | another register changes |
| x86-64, or another first byte | `ENOEXEC` |

The [workflow](../../.github/workflows/elf-launch.yml) does this on a GitHub
machine. [native/launched.txt](native/launched.txt) is what it printed.

## What it gives to DR01

DR01 asks for the seven obligations of a run, the fields of
[`RunsAs`](../../rattle/compiler/backend/refinement/linux/specs/Executable.antt),
on closed programs that only exit. [Started](src/Started.antt) has the part
that comes before them:

- `loads` and `has_no_writable_code` are the two conditions on the file in
  the compiler's `IsExecutableOf`. They hold for every closed file.
- `starts_exactly`: each process that the seven obligations speak of is
  `LoadsExactly`, and can reach the state in which it is about to run the
  word at the entry.

None of the seven is proved here. All of them speak of every state that the
process can reach, and DR03 ends at the first instruction.

## What builds on it

[DR06](contract/README.md) joins the postcondition in a source file to such a
file, and uses `always_exact` for the entry.

## Twelve images, checked by both kernels

The ten images of [cases](cases/README.md) and the two of
[larger](larger/README.md) are independently built programs. For DR11,
[kernels.py](kernels.py) takes one of them on ARM64 Linux, from nothing:

1. it builds the image from its source and compares its digest with the one
   in `cases.txt`,
2. from an empty cache, AnTT checks the theorems about it, and then each
   kernel of `antt-core`, the new one and the proved one, checks them again
   and finds no axiom,
3. it runs that very file 100 times, and each run ends with the status that
   was proved.

For one image it also shows that each kernel refuses the proof when one word
of the image is changed, and that a file with one byte changed is not started.

The [workflow](../../.github/workflows/linux-arm64.yml) does this with
`jobs=images`, one job and one machine for each image, with `antt` and
`antt-core` built from the same checkout. Run 52507905286 at commit 995bab18c passed
for all twelve.

| | |
| --- | --- |
| Hardware | GitHub's ARM64 runners, 4 cores and 15 GiB, Linux 7.0.0: Neoverse N2 for seven images, Neoverse V3 for five |
| AnTT's check, seconds and peak memory | 119 to 215 s, 3.7 to 4.0 GiB |
| The new kernel | 61 to 91 s, 2.5 to 2.6 GiB |
| The proved kernel | 67 to 98 s, 2.8 to 2.9 GiB |

Each time and each peak is the range over the twelve images.
[ran-kernels](ran-kernels/) holds what each job printed, one file for each
image, with its hardware and the SHA-256 of the two checkers it built.

To do one image here:

```sh
ANTT=/path/to/antt ANTT_CORE=/path/to/antt-core python3 -B arm64-evidence/dr/kernels.py OUT literal --controls
```

## What stays open

- **Later states.** The rights and the fetches are proved for the pages as
  `execve` left them, with the file's bytes unchanged in memory. `mprotect`,
  `mmap`, a stack that has grown and signal handlers are not covered. Pages
  below the stack are free for it to grow into, but not mapped yet.
- **A file from `rattle build`.** `Linked` speaks of the compiler's linker,
  but the file that was checked byte by byte is the small generator's.
- **The models.** 4 KiB pages, 48-bit addresses, a kernel that maps all
  pages at the start, and x86-64's order for memory accesses. No proof says
  that Linux or a processor agrees with them.
- **The record.** The recorder, `emit.py`, `ptrace` and `/proc` are trusted.

## Run it

This needs Linux, a built `antt` and Python 3. It takes about two minutes and
1 GiB of memory, and starts no ARM64 program.

```sh
ANTT=/path/to/antt arm64-evidence/dr/check.sh OUT
```

[check.sh](check.sh) checks everything from an empty cache. Then
[broken.py](broken.py) makes 23 changes, each on its own, to the file, the
conditions, the claims and the record, and the checker must refuse each at a
named place. [checked.txt](checked.txt) is the output of a whole run.
