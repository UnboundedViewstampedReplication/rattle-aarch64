# Baseline images on macOS

This relates the baseline words of a linked program to turns of the thread model, as `macos/shim.c`
and `macos/gate.s` run them. It is not the Linux theorem. Nothing here is about `macos.rt`, Apple's
tools, or the Mach-O file.

## Proved

`mac_follows` (`../macrun_theorem`) is the theorem for the linked words. It takes the premises that
the Linux theorem takes of the program and of the linker's layout of the generator's objects
(`IsLinkedBody`; the driver's published record doesn't carry this yet), a safe source, and a Mac
process that `MacLaunch` describes. Then the loaded process is the thread machine's first state, and
for every finite chain of `MacStep` from it that hasn't ended:

- each thread is sound (`IsSound`), so it has not come to an instruction or a call that the model
  has no step for,
- what a state of the chain looks like is shown by the source (`IsShown`).

A thread stops at its first call that is off the list: `MacStep` has no turn for it. A call on the
list may fail with an error that the model has a step for, and the thread goes on with that error.
Any other failure is no turn either. No debugger, simulator or run of the program takes part.

A planted `MacStep` that lets a thread take a turn past a `write` (`transfers`) is refused: the
checker reports that `is_served now.task_count (transfers it)` is `false`, not `true`.

Run `rattle-bazel test --define=a64_logic=on --define=a64_assembler=on
//compiler/backend/aarch64/proofs/refinement/macrun_theorem:macrun_theorem_test`, and the same
for `refinement/macrun:macrun_test`.

## `write` and `read`

`MacIoStep` adds the two calls that move bytes, and a panic's report. `mac_io_follows` (`../macrun_theorem`) is
`mac_follows` over such chains, and `specs/Lemmas/Events.antt` proves that the trace is what the
turns added, one turn after another, each event under the number of its thread. A reply longer than
the count is not allowed (`no_longer_write`, `no_longer_read`). Each event is the request, or the reply,
of the very call that its thread was in, and that call was decoded from the thread's registers
(`turns_are_of_their_calls`; from the launch on,
`mac_io_turns_are_of_their_calls` beside `mac_io_follows`), so it has the descriptor, the size and the buffer addresses
(`it.sent`, `it.filled`), which the trace doesn't show. A request's bytes are those there when the
thread gathered them (`gathers_what_is_there`; that the buffer still holds them when the request is
shown is a separate statement, not part of these), and a reply's are there once the call has copied
them (`reply_is_what_is_copied`, `copied_is_there`). Global order between threads, `join` and
exit are not claimed.

What is believed about macOS, in plain words:

1. A `write` changes nothing in the program's memory, and answers with a number of bytes up to the
   count, or a Linux error number.
2. A `read` changes bytes only inside the buffer you gave it, and answers likewise.
3. A call answers or never returns. It is never dropped half way, and nothing says that one returns.
4. A closed pipe gives an error, not a killing signal, as the program's start code asks.
5. A panic's report reads only its list of one buffer and the message, changes nothing in memory,
   and may never return. The model allows any result, so how much arrived is not claimed.

    xcrun clang -arch arm64 -O1 -Wall io_probe.c ../../../macos/gate.s -o io_probe
    ./io_probe && ! ./io_probe --plant && ! ./io_probe --plant-report

The probe tries full, short, empty, closed and negative-count calls on a Mac, with guard bytes
around the buffer. It passed on 28 December 2026, and its planted wrong expectation failed. It is a
test, not a proof.

## What the O3 driver builds

`mac_follows_built` (`../macrun_theorem`) is `mac_follows` for a file that a driver built. The
`holds_form` clause of the drivers' `executable` gives `HasCompiledForm`: the objects, which are the
program's code by O3 or by the baseline generator function by function, and the layout of the very
file returned, every object in it. The theorem takes that, so under `MacLaunch` of the file's words
every state of a `MacStep` chain shows only what the source does, with one thread or more as above.
It asks that the program is plain (`IsPlain`), and the clause that its functions call only each
other (`IsClosed`). The writer of the Mach-O, dyld, the OS and the CPU stay the premises listed
below; foreign code is not covered.

Run `rattle-bazel test --define=a64_logic=on --define=a64_assembler=on
//compiler/backend/aarch64/proofs/refinement/macrun_theorem:macrun_theorem_test
//compiler/backend/aarch64/o3_driver:o3_driver_test`.

## Fair runs

`mac_fair_built` (`../macrun_theorem`) says that each fair run of such a file is allowed by the
source (`Allows`). Its premises, besides those above:

- startup: `MacLaunch`, and the run's first state is the loaded process;
- scheduling: from each time on, each thread takes a turn unless it may stay in its call, and each
  buffered store lands (`FairMacRun`, `../macfair`);
- system calls: the turns are those of `MacStep`. A run that reaches a call off the list is no such
  run.

With a record of runs that only takes turns, the checker refuses the theorem. A refused proof shows
that our proof needs fairness, not that the claim is false without it: no unfair run that the source
forbids is shown. Termination is not claimed, and nothing shows that a fair run exists.

## Trusted

`specs/Trusted.antt`: `MacLaunch`, what a process is when the program gets control, `MacStep`, the
turns a Mac run is made of, and `MacIoStep`. `Stands` of the runtime theory is part of its meaning. A run is followed
up to the first moment that a thread gets past a call off the list.

## The check on a Mac

    python3 mac_check.py PROGRAM.elf PROGRAM.s
    python3 mac_check.py PROGRAM.elf PROGRAM.s --plant word    # has to fail
    python3 mac_check.py PROGRAM.elf PROGRAM.s --plant field   # has to fail

`PROGRAM.elf` and `PROGRAM.s` are what the compiler writes of one program for `aarch64-linux` and
`aarch64-macos`. The script makes the Mach-O with `macos/link.sh` and compares it with the linked
file: the same words but each `svc`, which is a branch to a stub that goes back to the next word,
stubs where the linked file has zeros after its code, and no instruction that names `x18`. Then the
shipped `shim.c` and `gate.s` run `mac_probe.s`, which writes out `pc`, `sp` and the argument block
as it finds them, and the script compares them with `MacLaunch`. It is a test of one program and one
launch, not a proof.

Run on 28 December 2026 with `examples/hello.rt` of the Mac kit: 24 calls, 13 checks of the launch,
both planted changes refused. SHA-256 of the two files:

    elf       185991828a4c0487fc7d1bc4c75bcaa871e7710b72cc01d812bc27ba7f84226e
    assembly  a022058ef6e9c01e2f0956eaaccad7db6674f369eef123202df8f94f04cb707c

## Premises

- The theorem's host is a model. It has `vdsoFile` none and the boot of the process. Such a host
  exists (`Hosts.antt` of `macrun_theorem`) when the program doesn't use AVX-512, the boot's settings
  are valid with 48-bit addresses, no vDSO, no extended features and no `fsgsbase`, and the launch
  blocks no `SIGPIPE`, is loose and has no system call filter.

- The loader maps the file's segments as linked, above 4 GiB and below 2^47.
- The Mach-O has the linked words, except each `svc`, which is a branch to its stub.
- The stubs stand after the code, in the same segment, where the linked file has zeros, or in the
  shim's own code segment where they don't fit. They too belong to the one `svc` step: the program
  neither loads from those addresses nor jumps to them but through a gate.
- No instruction of the file names `x18`.
- The program is started with at least one argument, and the arguments fit what a loaded file may have.
- No `mremap` finds the shim without room for its old range: it then leaves that range mapped and
  still answers the new one. Any other refused allocation is a failed call or ends the process.
- `mmap` gives fresh, zeroed pages, aligned to 16 KiB, above 4 GiB.
- The words show no more on Arm's weak memory than on the model's store buffers, as for Linux.

## The launch against the shim

Names are of `macos/shim.c` unless said. "Premise" is about macOS or the loader. "Chosen" is a value of the proof's own.
The stack's top is the 4 KiB boundary next above the argument strings' end, 12 KiB under the region's.

| What `MacLaunch` asks | What gives it |
| --- | --- |
| The file and the launch: path `argv[0]`, arguments, environment, no auxiliary entries | chosen, `main` |
| Segments of the file, mapped | premise |
| 64 MiB of stack and more, read and write, above an unmapped page | `main` |
| The argument block and its strings below the top, aligned | `main` |
| The strings end within 9 KiB of the top | `main` |
| `sp` | `main`, `rat_enter` of `macos/gate.s` |
| Addresses above 4 GiB and below 2^47, the base aligned | premise |
| The image's bytes | premise, the gates apart |
| `pc` at the start routine | `main`, `_rat_entry` of `cli/src/macos.rt` |
| Stack limit 64 MiB | `STACK_LIMIT`, `rat_linux_call` |
| No vDSO | no auxiliary entries |

`rat_enter` zeroes only `x29` and `x30`, and nothing is asked of the other registers.

## The calls

| Call | Steps of the model | Shim | Served |
| --- | --- | --- | --- |
| maps | reserves, grants, refuses | `map` | always |
| unmaps | removes, keeps | `unmap` | one thread, or both ends on 16 KiB |
| remaps | moves, refuses | `rat_linux_call`, 216 | one thread, 4 KiB aligned |
| advises | takes, has advised | `rat_linux_call` | always |
| starts a thread | grants, refuses | `spawn` | always |
| ends a thread | the thread leaves | `rat_linux_call`, 93 | |
| ends the process | ends | `rat_linux_call`, 94 | always |
| waits | skips the sleep | `futex` | always |
| yields | has yielded | `rat_linux_call`, 124 | always |
| sets up | set up | `rat_linux_call`, 134 | one thread |
| reads a size | tells it | `rat_linux_call`, 163, 179 | always |
| claims the stack | grants, refuses | `rat_linux_call`, 135 | always |

`write` and `read` are served by `MacIoStep`. Every other call is off the list, wakes among them.

## Calls with no buffer

Beside `write`, `read` and a report, `MacIoStep` takes the calls that read and write no byte of the
program (`is_plain` in `specs/Trusted.antt`), so the Mac theorem covers a run past them.

| Number | Call | Name in the trace | Answered by |
| --- | --- | --- | --- |
| 57 | `close` | `close` | `shim.c` |
| 23, 24 | `dup`, `dup3`, `dup2` | `dup`, `dup3`, `dup2` | `shim.c`; `dup2` is `dup3` to it |
| 25 | `fcntl`: `F_DUPFD`, `F_DUPFD_CLOEXEC`, `F_GETFD`, `F_SETFD` | `fcntl_dupfd`, `fcntl_dupfd_cloexec`, `fcntl_getfd`, `fcntl_setfd` | `shim.c` |
| 32, 46, 62 | `flock`, `ftruncate`, `lseek` | the same | `shim.c` |
| 50, 52, 166 | `fchdir`, `fchmod`, `umask` | the same | `shim.c` |
| 82, 83 | `fsync`, `fdatasync` | the same | `shim.c` |
| 172 to 177 | `getpid`, `getppid`, `getuid`, `geteuid`, `getgid`, `getegid` | the same | `gate.s` itself |

`specs/Lemmas/Calls.antt` has `answered_call`, the four turns of one of these calls, which add its
request and its reply, and `unlisted_is_silent`: a call that `is_moved` doesn't name adds no event.
`macrun_theorem/specs/Lemmas/Descriptors.antt` reads each call from the number in `x8`, with its
arguments, and states that each name has a row for its replies. `fcntl` with a lock command, such as
`F_GETLK`, writes memory and isn't listed. `F_GETFL` and `F_SETFL` aren't either. The shim swaps
`lseek`'s 3 and 4 and masks `F_SETFD`'s argument; neither translation is modelled.

The premise is `MacAnswers`: what macOS answers, translated by the gate and the shim, is a reply that
the model's row allows, and nothing else happens to the program's memory (`no_other_effect`). It is
assumed, not proved.

`macrun_theorem/specs/Lemmas/Closing.antt` follows one `close` on closed terms, through both
answers: the trap, the four turns, the way back and the `neg x1, x0` that reads the error. With 0,
`x0` and `x1` are 0. With `EBADF`, `x0` is -9 as a word and `x1` is 9, over the 100 that it held
before. The error is the result in the thread's `x0`: macOS's `errno`, which the shim reads and
turns into that number, is inside `MacAnswers`. The words are written out, no program's file, and
nothing here ran on a Mac.

## Past a thread's last instruction

`specs/Lemmas/Later.antt` goes from a turn of a thread to any later step of the chain: the whole
chain (`carried_on`), a trace that is the one before the turn with each turn's events after it, and
calls still decoded from their threads' registers (`still_decodes`). A thread that isn't there, with
nothing buffered, takes no turn (`absent_takes_no_turn`): one that is started later has had none
before its start.

`mac_carried`, in `macrun_theorem/specs/Lemmas/Later.antt`, adds the Mac theorem's source there, under
the theorem's own premises: the source shows what the process looks like at that step, and the thread
is sound unless the process has ended. The same file has a chain on closed terms in which the thread's
last instruction is a `nop`, and its `write` of two bytes puts the request and the reply on the trace
after it. Those words are written out, no program's file.

## The two exits

`specs/Lemmas/Exits.antt` has the two ways out. At Linux's `exit` (93), which the shim turns into
`pthread_exit`, the thread leaves and that is the only turn it has (`leaving_is_the_only_turn`): the
process doesn't end with it. At `exit_group` (94), which the shim turns into `_exit`, a turn ends the
process with the low byte of `x0`. C's `exit` has no call of its own here: what it runs first is the
program's code, and no handler of the C library is modelled. `macrun_theorem/specs/Lemmas/Exits.antt`
takes both on closed terms, with 0x107 giving 7. That the calls arrive with these numbers is read
from the registers; what macOS does for `_exit` and `pthread_exit` is the premise.

## From `main`'s return to the exit status

`macrun_theorem/specs/Lemmas/Returns.antt` runs the runtime's words after `main`'s call, `mov x0, x9`,
`movz x8, #94` and `svc #0`, from any registers: `ends_from_return` gives the turns after which the
process has ended with the low byte of `x9`, with no event added. The same file meets its premises
once on written-out words, where 263 gives 7.

It assumes, and does not derive:

- the thread is thread 0, is at the word after `main`'s call with `x9` holding what `main` returned,
  and the process has not ended: that `main` returns, and leaves its result there, is not proved here;
- the image has the three words at that address, inside its code, and the address plus 8 fits in 64 bits;
- neither of the first two addresses is a call of the kernel's, and the `svc` is not at an entry of
  the vDSO;
- the chip, its ABI and the image are the ones given: no launch, loader or program's file;
- the turns of the model are macOS's: the shim answers 94 with `_exit`.

It is one chain that ends so, not a statement about every chain, and it says nothing of whether a
program terminates. A program linked for libc's `exit` in place of `exit_group` is not covered.

## Not claimed

In the Mac theorem, any input or output but `write`, `read` and the calls with no
buffer, the exit status, termination, any call off the list, a real sleep
in a wait, and anything after a thread gets past a call off the list. A trap ends the process by a
signal. Whether the runtime's unmaps in a threaded program have the listed shape is not checked.

## Instructions and traps

`specs/Lemmas/Steps.antt` relates a thread's ordinary instructions and its traps to the turns of the
process. An instruction starts (`starts`) and ends in one turn that is the processor's step
(`ends`, and `advancing_is_an_instruction` the other way), and neither turn adds an event. At a call,
with none of its own stores left to land, the thread's only turn is into the one call that its
registers decode to (`trap_is_taken`, `trap_is_the_only_turn`). The premises are those of the
statements: what the thread is at, what `service_at` reads there, and that the instruction may retire
(`CanAct`, `MayRetire`). `macrun_theorem/specs/Lemmas/Ordinary.antt` has one of each on closed
terms, a `nop` and an `svc` that ends the process.

The `svc` here is the `svc #0` of the linked words, with Linux's number in `x8`. The gate that stands
there in a Mach-O, and the `svc #0x80` in it and in the shim, are not modelled: `MacLaunch` takes
them together as that one step. What a call does after the trap is not said here either. Its turns
are those of `KernelStep`, which `Events`, `Reports` and `mac_io_follows` speak of.
