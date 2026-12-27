# Darwin child processes

The [Mac shim](../../rattle/compiler/backend/aarch64/macos/process.h) can
start a local executable and wait for its exact process ID. This is a gate
extension for trusted native guests on Apple Silicon. The current Rattle
compiler cannot request it from a `.rt` file. No theorem covers these calls.

## Guest interface

Enter the [gate](../../rattle/compiler/backend/aarch64/macos/gate.s) with the
operation in `x8`. The two extension values are outside the Linux call table.
The signed result returns in `x0`. Errors are negative Linux errno values.

| Operation | Arguments | Success |
| --- | --- | --- |
| `0xf001` spawn | `x0` absolute executable path, `x1` argv pointer | Positive child PID |
| `0xf002` wait | `x0` positive child PID | Exit code 0 through 255, or 256 plus the Darwin signal number |

The path and arguments must be valid NUL-terminated strings. Pass an array of
64-bit pointers beginning with argv[0] and ending with a null pointer. Keep
the storage valid until spawn returns. Arguments are literal. The shim uses
`posix_spawn` without a shell or PATH search. The child inherits the environment,
working directory and descriptors not marked close-on-exec. It starts with an
empty signal mask and the default SIGPIPE action. Use trusted programs only.

Wait blocks on `waitpid` and retries interruptions. Wait once for each successful
spawn to reap the child. Waiting again returns `-10` (ECHILD). A zero, negative
or out-of-range PID returns `-22` (EINVAL).

## Native checks

Run from the repository root on Apple Silicon with Xcode command line tools.

```sh
(
  set -eu
  cd rattle/compiler/backend/aarch64/macos
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  xcrun clang -O2 -Wall -Wextra -Werror test-process.c -o "$work/check"
  "$work/check"
  sh link.sh test-process.s "$work/guest"
  "$work/guest"
)
```

The C test starts two copies of itself, waits in reverse order, checks exit
42 and signal termination, and checks bad inputs. The hand-written assembly
guest runs `/bin/test a = b` through the gate. It succeeds only if the child
exits 1 and a second wait returns ECHILD.

## What a Rattle binding would need

[std::process](../../rattle/library/std/src/process.rt) has no child API.
The [Linux library](../../rattle/library/std/src/os/linux.rt) declares named
system calls. The [resolver](../../rattle/compiler/resolve/src/headers/intrinsic.rt)
checks their signatures. The [ARM64 runtime](../../rattle/compiler/backend/aarch64/runtime/src/lib.rt)
generates routines from its [call table](../../rattle/compiler/backend/aarch64/runtime/src/calls.rt).
The [emitter](../../rattle/compiler/backend/aarch64/runtime/src/linux.rt) puts a
16-bit number in `x8`, emits `svc` and copies the result to `x9` for the
Rattle caller. The [Mac writer](../../rattle/compiler/cli/src/macos.rt)
replaces each `svc` with a branch through the gate.

A future Darwin library needs a Mac-specific compiler binding for both
operations, argument storage with checked lifetimes, and a child handle
that distinguishes exit codes from signals. This experiment leaves the
Linux call table and standard library unchanged.
