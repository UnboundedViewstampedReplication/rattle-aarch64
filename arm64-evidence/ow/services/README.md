# Linux service coverage on AArch64

[The coverage table](coverage.tsv) joins 93 service labels to the MIR
[call table](../../../rattle/logic/linux/calls/src/Calls.antt) and the AArch64
[routine specification](../../../rattle/compiler/backend/aarch64/runtime/specs/Calls.antt).
Line numbers refer to those two files. Several labels share a syscall number.
The MIR policy column quotes the source enum, where `tested` means an
argument predicate applies. Only the final two columns count executions.
A dash means no execution reported in this receipt.

| Group | Services | Inside conditional theorem | Excluded |
| --- | ---: | ---: | --- |
| OW10 files | 21 | 20 | openat |
| OW11 vectors | 8 | 8 | |
| OW12 sockets and options | 38 | 38 | |
| OW13 control, including descriptor commands | 26 | 24 | pipe2, fcntl_getfl |
| Total | 93 | 90 | 3 |

## ABI comparison (OW09)

[The public inventory](https://github.com/christopherowen/rattle-arm64/blob/b5b494aace4729ab09e4bdb8322d1c697b31651f/rattle/ports/arm64/overlay/bootstrap/backend/src/Runtime.antt#L67-L133)
supplies only the comparison labels, order and reference ABI fingerprint.
No other fork is required to build or test. For each row the fingerprint
takes the label, decimal Linux AArch64 syscall number and decimal width
mask separated by tabs, one LF per row. Bit i for i in 0 through 5
selects a register to narrow to 32 bits. Bit 6 signals a return value
in the language's file flag layout. Our form 7 represents that bit.
All 93 normalized numbers and masks match. The raw `fcntl_getfl`
mask is 3 here and 67 there. Both flag layouts exchange bits 14 and
15 with 16 and 17. `openat` translates x2, `pipe2` translates x1 and
`fcntl_getfl` translates a successful result. See
[the flag code](../../../rattle/compiler/backend/aarch64/runtime/src/flags.rt).
The width comparison alone says nothing about buffers, effects or errors.

## Reading the theorem column

The existing [IsPlain premise](../../../rattle/compiler/backend/aarch64/codegen/specs/Program.antt#L83-L97)
covers forms 0 and 1. [Services](../../../rattle/compiler/backend/aarch64/proofs/refinement/linux/specs/Lemmas/Services.antt#L166-L211)
filters translated forms and relates accepted numbers to language rows.
[SystemCalls](../../../rattle/compiler/backend/aarch64/runtime/theory/lemmas/SystemCalls.antt#L756-L806)
relates a defined footprint to the transferred buffers, given the operand,
argument and memory hypotheses. Indirect vectors have their own route in
[the Linux model](../../../rattle/compiler/backend/aarch64/proofs/refinement/linux/specs/Lemmas/Services.antt#L137-L151).
The [recorded backend tests](../../bazel.txt) include the runtime theory
and the Linux claim. This is a source inventory of their conditional
coverage. It does not certify 90 binaries or prove a Linux kernel correct.
[Local adapter proofs](proof/adapter/README.md) cover the three remaining
forms for completed requests. The production observer still lacks their
translation rows. The [wrapper proofs](proof/README.md) check registers
and operand footprints separately.
The [backend assumptions](../../../ARM64.md#limits) apply throughout.

## Native service comparisons (OW22, OW25)

The [4 KiB run](linux-4k.txt) used AArch64 Linux 7.0.14 in Docker Desktop's
VM on Apple Silicon. The [64 KiB run](linux-64k.txt) used Linux 6.8.0-163
under QEMU 8.2.2 TCG. The same statically linked executable ran on both.
Each kernel got 502 requests in C reference mode and the same 502 through
the Rattle routines. All 93 services succeeded at least once. For the 92
services other than `getpid` we also exercised errors. The counts in the
table are per kernel and per mode, 252 successes and 250 errors including
repeated operations. There were no unavailable calls in this corpus.

[The driver](compare.c) uses our own cases. It compares regular and
positional file operations, EOF inside an iovec, message vectors, a TCP
loopback client and server, a Unix stream pair, descriptor flags, all
15 `fcntl` cases, three `ioctl` selectors, socket options, polling and
timers. The two processes must exit 0 and print byte-identical normalized
results on each kernel. The second SHA-256 in each program run identifies
that transcript. A mismatch fails [the comparison](run.sh).

[The generator](generate.sh) builds the existing native test harness from
the runtime's Rattle source using the unproved compiler path. It emits
the real AArch64 wrapper instructions. [The linker script](package.sh)
keeps the original and a second copy with each `svc` replaced by a branch
to a register snapshot. This copy compares x8 and x0 through x5 to the
reference syscall number and argument values, including clearing injected
upper bits of narrow operands. It issues no kernel calls. The real wrapper
then executes unmodified. Linux C headers independently check all numbers.
The harness supplies the runtime's test stubs, selects the syscall path
for clocks and uses the GNU linker. These are wrapper and program tests,
not a replay of another compiler's corpus or a proof of a linked Rattle ELF.

The comparison uses exact return values, negative errno and deterministic
payload bytes. It checks PIDs against libc, file size and type instead of
inode or timestamps, directory names instead of offsets, and loopback
addresses with the port assigned for that connection. TCP information
compares the socket state, omitting time-dependent fields. Monotonic time
must lie between two libc readings with valid nanoseconds. Random data must
fill the requested length, change the payload and preserve adjacent guard
bytes. Sleep requests compare status. Invalid inputs used to elicit errors
can fall outside the language's allowed argument predicates.

## Reproduce

From the repository root on AArch64 Linux, use the built `rattle` CLI, Bash,
Python 3, GCC with static libc, coreutils and a writable `/tmp`. The two
processes need only local loopback and files they create themselves.

```sh
s=arm64-evidence/ow/services
w=$(mktemp -d)
RATTLE=rattle/build/rattle "$s/generate.sh" "$w"
"$s/package.sh" "$w"
(cd "$w/guest" && ./run.sh)
```

The same `generate.sh` also works with the AArch64 Mac `rattle-host`.
Run `package.sh` in Linux after transferring the work directory. To run
the static binary on the second kernel use
[the guest runner](../guest/boot.sh) with `"$w/guest"` and the 64 KiB kernel
image. Keep stdout for each run. Regenerate the table from both receipts
with the command below. Omitting `--receipts` reports source coverage only.

```sh
python3 -IB "$s/coverage.py" --receipts "$s/linux-4k.txt" "$s/linux-64k.txt" | cmp - "$s/coverage.tsv"
```
