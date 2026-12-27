# Darwin APIs from Rattle

These examples target Apple Silicon with Xcode command line tools. Run the
commands from the repository root with a trusted [native bootstrap](../bootstrap/README.md)
in `$NATIVE`. The two example builds use the baseline backend and the Mac gate.
They have no proof for host behaviour.

## Process and user identity

[The Darwin library](library/lib.rt) provides six functions returning `u32`.
They query the current PID, parent PID, real and effective UID, and real and
effective GID. The library uses existing `std::os::linux` declarations. For
these six operations the [gate](../../rattle/compiler/backend/aarch64/macos/gate.s)
calls libSystem directly and zero extends its 32-bit result. The ordinary
native bootstrap can build this two-crate example.

```sh
work=$(mktemp -d)
python3 -B macos/bootstrap/build.py "$NATIVE" macos/darwin/identity.crates \
  -o "$work/identity" --run
RATTLE_NATIVE_PREFIX="$NATIVE" python3 -B macos/darwin/test_bind.py -v
```

The test compares all six numbers with host observations of the child process
it started. A standalone invocation prints the six numbers in the same order.

## Running a child process

[The experimental module](process.rt) exports the following API through the
Darwin library only when built with [bind.py](bind.py).

```rust
pub enum Status {
    Exited(u8),
    Signaled(u8),
}
pub fn run(program: &str, args: &[&str]) -> Result<(u32, Status), isize>
```

Pass a trusted executable's absolute path and the literal arguments following
`argv[0]`. The binding owns the NUL-terminated buffers until spawn returns.
It rejects relative paths and embedded NULs with `Err(-22)`. The shim uses
`posix_spawn` without PATH lookup or a shell. The child inherits the working
directory, environment and descriptors described in the [gate ABI](README.md).
The function waits synchronously for that PID. Success returns the reaped PID
and the child's exit code or signal number. Spawn or wait failures return
a negative guest errno. The API has no timeout, redirection or asynchronous
child handle.

Use the complete [second native rebuild](../rebuild/README.md) in `$REBUILT`
and its matching Linux source handoff in `$HANDOFF`. A standalone bootstrap
package omits these development inputs. Run the prerequisite check before
building a single-file `.rt` application.

```sh
python3 -B macos/darwin/bind.py "$REBUILT" "$HANDOFF" --check
work=$(mktemp -d)
python3 -B macos/darwin/bind.py "$REBUILT" "$HANDOFF" \
  macos/darwin/examples/children.rt -o "$work/children"
"$work/children"
RATTLE_NATIVE_PREFIX="$NATIVE" RATTLE_REBUILT_PREFIX="$REBUILT" \
  RATTLE_HANDOFF="$HANDOFF" python3 -B macos/darwin/test_bind.py -v
```

The check verifies the handoff, the input manifest, the two matching sets of
compiler object and interface hashes, the rebuilt compiler's signature, and
the required modules. It does not compile programs. The test builds the
[example](examples/children.rt), checks literal arguments, exit codes 0 and
1, invalid paths and arguments, a missing executable, and a local helper
terminated by SIGTERM. Existing output files are refused.

## How the extension works

Only built-in libraries can declare named system calls. The script copies
the handoff's `std` sources to a temporary directory, adds a module there,
and builds a private `std`, the Darwin library and the application. It also
builds a [separate link command](link.rt) against the rebuilt compiler objects.
That command adds two definitions named `darwin_spawn` and `darwin_wait`
with private gate operations `0xf001` and `0xf002`. It passes the in-memory
image directly to the Mac assembly writer and emits no Linux executable.
The ordinary compiler, checked-out library, Linux system call table and proof
inputs stay unchanged. These operations are specific to this Mac runtime.

Without environment variables, `python3 -B macos/darwin/test_bind.py -v`
runs preflight tests. On Apple Silicon with Rust it also exercises the argument
and status handling using Rust and C against the actual shim. This control
bypasses Rattle lowering and the assembly gate. Only the two Rattle tests
exercise the native compiler. Check their individual results and skips.
