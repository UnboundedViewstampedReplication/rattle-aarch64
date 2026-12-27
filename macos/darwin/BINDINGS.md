# Darwin APIs from Rattle

An experimental, private build of the standard library exposes six identity
functions, synchronous process execution and child status in
`std::os::darwin`. It targets Apple Silicon on macOS 15 or newer. These
programs use the baseline backend and the Mac gate. No proof covers them.

## Install once and build two applications

Run from the checkout root with Python 3 and the Xcode command line tools.
On macOS 15 also provide [Darwin LLD](../README.md#mach-o-objects-and-llvm-linking).
Set `$REBUILT` to the complete [second native rebuild](../rebuild/README.md)
and `$HANDOFF` to its matching Linux source handoff, including `rebuild/`.
A standalone bootstrap package omits those development inputs.

```sh
work=$(mktemp -d)
profile="$work/profile"
python3 -B macos/darwin/bind.py "$REBUILT" "$HANDOFF" --check
python3 -B macos/darwin/bind.py "$REBUILT" "$HANDOFF" --install "$profile"
"$profile/bin/rattle-darwin" --check
"$profile/bin/rattle-darwin" macos/darwin/examples/who.rt -o "$work/who"
"$work/who"
"$profile/bin/rattle-darwin" macos/darwin/examples/profile.rt -o "$work/child"
"$work/child"
```

[who.rt](examples/who.rt) imports `std::os::darwin` and prints the current PID,
parent PID, real and effective UID, and real and effective GID in that order.
[profile.rt](examples/profile.rt) also runs `/bin/test` with literal arguments
containing a space and a star. It requires a successful exit and prints the
child PID as a seventh field. Every identity function returns `u32`.

Use a new directory outside the rebuild prefix and handoff. To keep the
installation, choose a persistent path for `profile` or move the whole
directory after installation. It includes a native compiler, a separate
Darwin linker, private standard library objects and interfaces, the Mac
runtime and the build scripts. Later builds need only the profile, the Mac
tools above and one standalone `.rt` file. The driver snapshots that file as
`main.rt`. Sibling modules, project manifests and multiple crates are outside
its scope. Give each program a new output path outside the profile in an
existing directory. Remove the profile directory to uninstall it.

The first check verifies the handoff, source manifest, matching compiler
stages and required modules. The installed command checks the profile file
hashes and the ad hoc signatures on its two Mach-O tools. It reports the
input manifest hashes in `darwin.json`. Use trusted artifacts. These checks
detect changes against the recorded hashes and cannot authenticate the
source. This local development profile omits distribution notices and is
intended for private builds only.

## Install from one Mac pass

The default installer requires two matching rebuilds. For development, the
[one-pass instructions](../inspect/README.md#one-native-pass) also produce
a usable compiler and its internal objects. Follow those instructions first,
including recording the report digest and setting all four environment
variables. Then use a new profile directory outside the three inputs.

```sh
work=$(mktemp -d)
profile="$work/profile"
python3 -B macos/darwin/bind.py "$RATTLE_NATIVE_PREFIX" "$RATTLE_HANDOFF" \
  --single-stage "$RATTLE_SINGLE_STAGE" --stage-sha256 "$RATTLE_STAGE_SHA256" \
  --install "$profile"
"$profile/bin/rattle-darwin" --check
python3 -B macos/darwin/test_bind.py -v
```

The installer checks the compiler and library against the trusted report
before and after building the profile. It records `single_stage_sha256` in
`darwin.json`. This path tests the same applications and process calls.
It establishes no agreement between separate compiler builds.

## Run a child process

[The process module](process.rt) provides this interface.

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

## Compatibility examples

The ordinary [native bootstrap](../bootstrap/README.md) in `$NATIVE` can
build the original two-crate identity example. For a one-off build of an
older program importing the `darwin` crate, `bind.py` builds a temporary
profile with a compatibility crate that reexports the same functions.

```sh
work=$(mktemp -d)
python3 -B macos/bootstrap/build.py "$NATIVE" macos/darwin/identity.crates \
  -o "$work/identity" --run
python3 -B macos/darwin/bind.py "$REBUILT" "$HANDOFF" \
  macos/darwin/examples/children.rt -o "$work/children"
"$work/children"
```

## Verification

```sh
RATTLE_NATIVE_PREFIX="$NATIVE" RATTLE_REBUILT_PREFIX="$REBUILT" \
  RATTLE_HANDOFF="$HANDOFF" python3 -B macos/darwin/test_bind.py -v
```

The three Rattle tests compare all six numbers with host observations, check
the [child example](examples/children.rt) including failures and SIGTERM,
and build both installed applications after moving the profile. The last
test also checks that the libraries retained their hashes and timestamps.
Without the environment variables the native compiler tests are skipped.
Preflight tests check the source overlay, launcher, integrity errors and
prerequisites. On Apple Silicon with Rust a separate control exercises
arguments and status using Rust and C against the actual shim. This control
bypasses Rattle lowering and the assembly gate.

## How the extension works

Only built-in libraries can declare named system calls. During installation
[bind.py](bind.py) extends `os.rt` in a temporary copy of the handed-off
`std` sources and adds two modules there. The [identity wrappers](library/lib.rt)
reuse the existing `std::os::linux` declarations. For these six operations the
[gate](../../rattle/compiler/backend/aarch64/macos/gate.s) calls libSystem
directly and zero extends its 32-bit result.

The [separate link command](link.rt) uses the rebuilt compiler objects.
It adds definitions named `darwin_spawn` and `darwin_wait` with private
gate operations `0xf001` and `0xf002`. It passes the in-memory image directly
to the Mac assembly writer and emits no Linux executable. The ordinary
compiler, checked-out library, handoff, Linux system call table and proof
inputs stay unchanged. These operations are specific to this Mac runtime.
