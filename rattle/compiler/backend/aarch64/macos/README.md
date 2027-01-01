# Programs that run on macOS

`build` and `link` with `--target aarch64-macos` write assembly, not an executable. A Mac makes the executable of
it with Apple's assembler and linker:

    rattle build --unproved --target aarch64-macos ... --output cat.s ...
    compiler/backend/aarch64/macos/link.sh cat.s cat

The translator in `compiler/cli/src/macos.rt` reads the program's unstripped
ARM64 ELF. It uses the linker's function symbols to turn `svc` instructions into
branches to stubs. The gaps between functions can contain recipe data with
the same bit pattern, so those bytes must stay intact. The translator relies
on complete function symbols in address order from this linker. `gate.s` keeps the registers as Linux does, and `shim.c` answers the calls with
`libSystem`'s. The code generators, the linker and the output for Linux and x86-64 are as they were.
The stubs follow the code, or all of them go to the section `__TEXT,__rat_stubs` if they don't fit before the
variables.

**No theorem covers the Mac file that `link.sh` makes.** The final theorem speaks of a Linux executable and a Linux process.
Of the file that the [writer](writer/src/lib.rt) makes, it is proved that it carries the linked image
([what exactly](../../../../../macos/native/README.md#what-is-proved-of-the-written-file)).
Trusted: `macos.rt`, `shim.c`, `gate.s`, Apple's assembler, linker and ad-hoc signature, dyld, `libSystem`, XNU,
libpthread's layout of thread slots (`TPIDRRO_EL0`, which each thread checks), and that `x16` and `x17` hold
nothing at any `svc`.

## What runs

The gate calls six libSystem functions directly on the host stack. They
return process, parent process, real and effective user and group IDs. The
shim handles the other supported operations, including

- File and directory access, metadata, links, offsets, locks and timestamps
- Pipes, descriptor flags, vectored I/O, poll and select
- TCP, UDP, Unix sockets and a subset of socket options
- Signal subscriptions for the seven signals exposed by the standard library
- Thread creation, futex wait and wake, clocks, random bytes and basic memory management

Run the runtime checks from this directory on an Apple Silicon Mac with macOS 15 or
newer, Python 3 and Xcode command line tools.

```sh
python3 test-runtime.py
```

The tests call the translation functions with Linux register values. Assembly guests
exercise thread creation, synchronization, process launch and status. Another
compares six IDs with the host and checks register and flag preservation. The network
tests need local socket binding. Use `--offline` to skip that suite explicitly.
Changing the deployment target tests the executable header. It does not emulate
a different operating system.
[The declarations](../../../../../macos/declarations/README.md) that this layer relies on are compared with the
installed SDK while compiling. Add a row there for a new Darwin function, field or constant.
[What each call does to registers and stacks](../../../../../macos/frames/README.md) is measured
separately. All are kept, except that a new thread doesn't get its parent's vector registers.

## Names

`link.sh` refuses an image that defines a name which the runtime imports, such as `_write`. The linker would
give it the runtime's calls without a warning. Of a program, `macos.rt` names only `_rat_image` and
`_rat_entry`, and of a library its exports too, so `macos/library/build.py` has the same check.
[The checks](../../../../../macos/checks/COLLISIONS.md) try every name.

## Calls on lists of buffers

`readv`, `writev`, `preadv`, `pwritev`, `sendmsg` and `recvmsg`. What MIR
may pass them, and which bytes they may read and fill, is the Linux host
model: [Vectored.antt](../../../../logic/linux/calls/src/Vectored.antt) and
[Messages.antt](../../../../logic/linux/calls/src/Messages.antt). A list has
at most 1024 entries of 16 bytes, no filled buffer overlaps the list or the
message's header, and the header is 56 bytes without control data. On a Mac
the shim answers as follows. [test-io.c](test-io.c) and
[test-net.c](test-net.c) check each line.

| Condition | `readv`, `writev`, `preadv`, `pwritev` | `sendmsg`, `recvmsg` |
| --- | --- | --- |
| Success | the bytes moved, short at the end of a file | the bytes moved |
| Descriptor not open, or not for this direction | -9, also for an empty list | -9 |
| Position on a pipe | -29 | |
| More than 1024 entries | -22 | -90 |
| Negative offset | -22 | |
| No list or header, or a buffer that can't be accessed | -14 | -14 |
| Control data | | -95 |

`recvmsg` writes what Linux writes of the header: the name's size where the
header has a name, the control data's size and the message's flags. It reads
the header once, at the start. So the other bytes, those of the first 48 too,
keep what they have, and a header whose first 8 bytes can't be written is
accepted. A change that another thread makes to the header during the call
doesn't reach the call. This is checked by tests, not proved: what the Mac's
kernel does with the buffers, how much it moves and which bytes arrive are
trusted. `pread` isn't covered.

## Limits

Only use trusted programs. The shim trusts guest pointers. Unknown system calls stop
with status 125. Unsupported options can return errors. Unknown Darwin errors map
to Linux EIO. Directory enumeration supports rewinding but no arbitrary seeks.
Duplicated directory descriptors share the cursor. An active stream uses one
private descriptor that dup3 cannot replace. A signal subscription
uses a kqueue and reports the signal number. It does not reproduce Linux pending
signal or thread-directed delivery semantics. A receive without room from a Unix
stream returns 0 at once, where Linux waits for data. On macOS 27.3 a read from a
Unix stream can sleep on after the other end's `shutdown`, [without this layer
too](../../../../../macos/repeat/README.md#what-it-found). Abstract socket names and arbitrary
ioctls are unsupported. Some descriptor flags require multiple calls on older Macs.
A 16 KiB page is unmapped with the last guest page of 4 KiB in it. For shared
and file mappings only complete pages are. Discard requires one tracked,
writable private anonymous range. See the [backend replay](../../../../../macos/optimizer/README.md#backend-replay-from-mir)
for a native compiler experiment using archived intermediate files.

Each system call ends in a `b` to the gate, which comes before the program in memory. Read-only data
and code therefore have to end within 128 MiB of the gate. Apple's linker places the program 16 MiB
above the gate, which leaves it 112 MiB. The linkers refuse a larger program.
[Branch reach](../../../../../macos/checks/REACH.md) has the exact limits.

`compare.sh` compares a program with its Linux run on 20 inputs and checks that it catches a planted fault.
`tool.rt` is `macos.rt` as a program of its own, for that script: copy the two files into one folder and build
`tool.rt` for `aarch64-linux`.
