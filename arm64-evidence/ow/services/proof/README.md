# Linux service proofs

The [service inventory](../coverage.tsv) names 93 entry points. The
[checker receipt](checked.txt) records 187 AnTT declarations across five
modules and 186 symbolic checks of the generated syscall paths. The two
checks use the same service names, syscall IDs and MIR width masks.

## What AnTT checks

* [Lib](src/Lib.antt) instantiates `Dispatch` for every entry. It checks
  the actual MIR routine, command selection and permission for replies
  from −4095 through −1. MIR permits failure even for `getpid`. The real
  kernel tests exercise success only for that service.
* [Files](src/Files.antt) and [Translated](src/Translated.antt) cover
  the 21 file services. The statements name sent and filled ranges,
  path conditions, descriptor creation, replacement and close effects,
  including the model's treatment of a failed close. The three flag
  adapters have separate success bounds. A fresh descriptor requires a
  pending action and an unused number. Taking it keeps the live status
  of every other descriptor.
* For the eight vector and message operations, `within` proves by
  induction that a successful byte count fits the listed sizes.
  `prefix` checks each consumed segment and passes the residual count
  to the tail. `avoids` excludes writable entries overlapping a table
  or header under the model's `may_list true` premise. The existing
  [vector](../../../../rattle/compiler/backend/aarch64/runtime/theory/lemmas/Vectored.antt)
  and [message](../../../../rattle/compiler/backend/aarch64/runtime/theory/lemmas/Messages.antt)
  lemmas supply shared memory hypotheses. This does not require the data
  entries to be pairwise disjoint.
* [Sockets](src/Sockets.antt) checks the 38 socket cases, including all
  25 option names. Each statement shows the operand form and permissions
  under its stated conditions. The Linux tests also probe ABI inputs
  outside those conditions, such as a positive linger duration and
  smaller address buffers. Those runs supply no MIR proof.
* [Control](src/Control.antt) and [Translated](src/Translated.antt)
  check 26 services, including poll entries, clocks, random bytes,
  `eventfd2`, `pipe2`, 15 `fcntl` and three `ioctl` commands.

## What the instruction check assumes

[wrappers.py](wrappers.py) decodes [emitted words](words.tsv) and uses
Z3 bit vectors. It checks registers x0 through x5 and x8 at the syscall,
the service tag, x9 on return and preservation of non-scratch registers.
Each initial register is arbitrary. The syscall returns a value in the
specified width class or a Linux errno in x0 and preserves the other
registers. Kernel memory effects are external to this check.
For `clock_gettime` it assumes correctly relocated settings and a zero
clock slot, selecting the syscall fallback. The vDSO path is outside it.
A negative control changes one legal shift in `openat` and requires a
counterexample. An independent field permutation checks the flag mapping
and its inverse.

The [existing conditional refinement](../README.md#reading-the-theorem-column)
still admits 90 entries. The local adapter checks cover `openat`,
`pipe2` and `fcntl_getfl`. Extending the whole-process theorem to them
requires composing flag translation with Linux event and descriptor
refinement. The Z3 check and AnTT statements are separate obligations.
The counts above do not establish that composition or model an entire
linked executable.

## Replay

From the repository root, use Bash, the repository's AnTT binary, Linux
build utilities and Python 3 with `z3-solver`. The checker regenerates
the call table in a temporary tree and uses no AnTT cache.

```sh
s=arm64-evidence/ow/services
ANTT=/path/to/antt "$s/proof/check.sh"
python3 -B "$s/proof/wrappers.py"
```

To compare freshly generated machine words, keep the work directory
`$w` from the [Linux reproduction](../README.md#reproduce) and run

```sh
python3 -B "$s/proof/wrappers.py" --extract "$w/out/linux" | cmp - "$s/proof/words.tsv"
```
