# Call a Rattle module from Python

The bridge runs one local executable per function call. Calls accept booleans,
fixed-width integers, floats, chars, `#[repr(C)]` records and optional
references ([below](#floats-chars-records-and-optional-references)). Python checks names, arity, argument types and ranges
before starting the child. Use trusted code. Process isolation lets Python
survive a panic or a crash. It does not sandbox file access or other effects.

## Install the bridge

Use macOS 26 or newer on Apple Silicon with native arm64 Python 3.9 or later
and Apple's command line tools. The wheel is called `rattle-arm64-py`.
It still imports as `rattle_py`, so use a fresh environment if you have the
older `rattle-py` package. No Python dependencies are required.

With a local wheel in your current directory, try a function from the
included [example](scoreops.rt). Only the first command needs Homebrew.

```sh
brew install parasxos/tap/rattle-arm64
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install --no-index --no-deps ./rattle_arm64_py-*.whl
python3 -m rattle_py doctor
python3 - <<'PYTHON'
from pathlib import Path
import rattle_py

with rattle_py.imports(Path(rattle_py.__file__).parent / "examples"):
    import scoreops
    print(scoreops.advance(7, 3))  # 10
PYTHON
```

The bridge finds `rattle-mac` on PATH and uses its bundled bootstrap driver.
The doctor runs the kit's runtime probe. For 0.4.2 it reads the Homebrew keg
version and build metadata. Newer kits report their own identity and refuse
mixed installations. The example runs without proof checking. Checked modules
still need the checkout and an explicit kit as described below.

To build that wheel yourself, run from the checkout root. The second command
also builds a wheel, installs it in a temporary environment and tries the
example outside the checkout with no Python or Rattle path overrides.

```sh
python3 -m pip wheel --no-index --no-deps --no-build-isolation ./macos/python
python3 -B macos/python/test_discovery.py --installed
```

To select a [local bootstrap](../bootstrap/README.md) instead, set
`RATTLE_PY_NATIVE` to its prefix and `RATTLE_PY_DRIVER` to the absolute path
of `macos/bootstrap/build.py`. Unset both to return to automatic discovery.

## Run a project live and ask where an action was made

The installed module carries the server of the [live page](../page/README.md).
`trace` runs a project, sends it actions, and prints as JSON where each element
of its page was made, with the line of the source that the running version was
built from and the calls that led there. `live` prints the page's URL and serves
it until Ctrl-C.

```sh
python3 -m rattle_py trace macos/page/demo/app.crates --prefix "$RATTLE_PREFIX" --send add --action add
python3 -m rattle_py live macos/page/demo/app.crates --prefix "$RATTLE_PREFIX"
```

```python
from rattle_py import live

with live.start("macos/page/demo/app.crates", prefix=prefix) as app:
    app.send("add")
    print(app.trace("add")[0]["at"]["text"])
```

An element made without the marking macros has `"at": null`. The build uses the
installation's own driver and linker, and the system's tools. A project with a
`proof.crates` manifest needs the checkout for its proof-gated trials.
`python3 -B macos/python/test_live.py` checks this from an isolated installation.

## Use LLVM directly for u32 functions

For [bitops.rt](bitops.rt) the explicit LLVM path works with Python 3.9+
and Apple's command line tools on Apple Silicon macOS 15 or later. It
needs neither a Rattle bootstrap installation nor rustc. Install the
bridge from the checkout as above so the tool wheel includes the
[shared expression translator](../llvm/README.md).

```sh
python3 -m rattle_py check macos/python/bitops.rt --llvm
python3 -m rattle_py wheel macos/python/bitops.rt --llvm -o dist
```

`check` validates the supported signatures and bodies, compiles a native
module and probes its interface. Use the same mode explicitly from Python.

```python
import rattle_py

with rattle_py.imports("macos/python", llvm=True):
    import bitops

assert bitops.advance(total=4294967295) == 0
assert bitops.fold(value=65538) == 3
try:
    bitops.require_nonzero(0)
except rattle_py.RattlePanic as error:
    assert str(error) == "expected nonzero"
assert bitops.require_nonzero(37) == 37
```

`rattle_py.load(path, llvm=True)` builds a fresh module. The LLVM option
cannot be combined with a prelinked executable or explicit compiler paths.
It ignores the bootstrap environment variables and never falls back to
another compiler. Modules expose `__rattle_backend__ == "llvm-u32"`.

The input starts with `#![dialect(Rust)]` and contains one or more
`pub fn name(arg: u32) -> u32` definitions. Use one named argument and
an explicit result. Expressions use wrapping add, subtract and multiply,
bitwise operators, bounded literal shifts, immutable local bindings and
an optional final conditional. Functions cannot call each other. The
shared expression limits apply, including 32 KiB of ASCII and 512 tokens
across this module. The adapter compiles function bodies into LLVM IR,
then Clang optimizes them at O3. A small C adapter implements the scalar
process protocol. This mode checks only this syntax and these types.
It does no general Rattle semantic analysis or proof checking.

One optional guard may appear at the beginning of each body. For an
argument called `value`, its exact form is
`if value == 0u32 { panic!("expected nonzero"); }`. Use a fixed message
of 1 to 96 ASCII characters starting with a letter or digit and containing
only letters, digits, spaces, underscores, dots or hyphens. The native
branch runs in the child. Only a zero argument to that function, exit 86,
empty stdout and the expected source, function and message record on
stderr produce `RattlePanic`. Other failures, including SIGILL in this mode,
produce `RattleCrash`. Arbitrary panics and formatted messages are unsupported.

Install the resulting independent module on another compatible Mac.
It contains the prelinked program and its Python runtime. It needs no
toolchain, bridge or checkout on that machine.

```sh
python3 -m pip install --no-index --no-deps dist/bitops-*.whl
python3 -c 'import bitops; print(bitops.distance(23))'
```

Catch `bitops.runtime.RattlePanic` when using the installed wheel.

## Load source through the bootstrap

[scoreops.rt](scoreops.rt) is a complete example. Use a single UTF-8 file
named for the module. Include a `pub fn` for each export and specify its
return type. Private helpers are allowed. The small signature scanner supports
ordinary top-level functions with named parameters. It rejects generics,
references, lifetimes, raw strings, public types and contracts in exported
signatures. It does not expand macros or resolve imports. Keep the module
self-contained. The Rattle compiler checks the generated calls. The bootstrap
links without proof checking.

```python
import rattle_py

with rattle_py.imports("macos/python", timeout=5):
    import scoreops

assert scoreops.advance(total=-2, points=5) == 3
assert scoreops.accepted(10, True)

try:
    scoreops.require_nonzero(0)
except rattle_py.RattlePanic:
    print("assertion failed in the child")
```

The scoped finder runs after normal Python resolution. It handles top-level
modules from that one directory. Already imported modules follow Python's
usual `sys.modules` rules. For a fresh build use
`rattle_py.load("macos/python/scoreops.rt")`. Pass `prefix=` and `driver=`
to either call to override the environment.

| Rattle | Python argument and result |
| --- | --- |
| `bool` | `bool` |
| `i8`, `i16`, `i32`, `i64` | `int` within the signed range |
| `u8`, `u16`, `u32`, `u64` | `int` within the unsigned range |

Annotations and `inspect.signature` use the Python types. The function's
docstring shows the exact Rattle types. An incorrect type raises `TypeError`
and an integer outside its range raises `OverflowError`. A boolean cannot
stand in for an integer.

### Prove a module before building it

```sh
python3 -m rattle_py wheel macos/python/clamp.rt --checked --prefix "$KIT" -o dist
```

`KIT` is an unpacked Mac kit.

With `checked=True` (`--checked`) the module and the generated wrapper go
through the proof checker. Without a verdict `ProofError` is raised and no module or wheel
is made. With a kit whose linker takes images, the program is the executable
that the verdict compiled; with kit 0.3.2 it is compiled again from the same
private copy of the source and linked by Apple's tools.
[clamp.rt](clamp.rt) has a precondition and a postcondition.

What a caller must do, and what is proved:

- A `requires` of an exported function is one comparison between integer
  parameters and literals. The bridge tests it and raises
  `PreconditionError` before anything runs; the wrapper tests it again, and the
  proof gets the precondition from that test. Longer conditions are refused.
- The proof covers the Rattle of the module and its wrapper: the `ensures`,
  and that they don't fail at run time where the language requires a proof.
  It doesn't cover the Python side, the process bridge, the compiler's code
  generation, the linker or the system. Termination is proved only where the
  source asks for it.
- Only `requires` and `ensures` written in the module are claims; a function
  without them promises nothing about its result.

It needs this checkout (set `RATTLE_PY_CHECKOUT` for an installed bridge). The
first build also proves the standard library, which takes tens of minutes and
is cached. Handles and buffers aren't supported in this mode.

```sh
RATTLE_PY_NATIVE="$KIT" python3 -B macos/python/test_checked.py
```

### Redundant calls

```python
dot = rattle_py.Redundant(module.dot, repeatable=True, corrections=1)
```

Each call runs in two separate processes, one after the other, and their replies
must be equal. When they differ, or a copy crashes, times out or replies badly,
a third copy settles it if two of the three agree; this happens at most
`corrections` times, and with 0 a difference only raises `Disagreement`.
`disagreements`, `corrected` and `last` report what happened. Buffers and
output records are written only after an agreement. A panic in both copies is
raised as usual. Opt in with `repeatable=True` only for a call that may safely
run more than once; functions of a module with handles can't be wrapped. The
copies share the machine and the program, so a wrong program, or the same fault
twice, agrees with itself.

```sh
RATTLE_PY_NATIVE="$HOME/rattle-native" python3 -B macos/python/test_redundant.py
```

### Objects that stay in the program

A `pub struct` without `#[repr(C)]` is opaque: its fields are never seen by
Python. A function that returns one gives a handle, and a parameter of `&T`,
`&mut T` or `T` takes it; by value moves the object, and the handle is closed.

```python
with handles.new_counter(1) as counter:
    handles.add(counter, 40)
    print(handles.total(counter))
```

`close`, leaving the `with` block and collection of the handle drop the object
in the program, once between them. A closed or moved handle, another loaded
module's handle, another type and one handle twice in a call are refused before
anything is sent. Such a module's program stays running while the module does:
a panic, a crash or a timeout ends it, and every handle then raises
`HandleError`. Objects still held when Python exits aren't dropped.

```sh
RATTLE_PY_NATIVE="$HOME/rattle-native" python3 -B macos/python/test_handles.py
```

### Floats, chars, records and optional references

| Rattle | Python argument and result |
| --- | --- |
| `f32`, `f64` | `float`; an `int` is refused, and so is a finite value outside `f32` |
| `char` | a `str` of one character that isn't a surrogate |
| `#[repr(C)] pub struct` with public scalar fields | a dataclass of the same name that the module provides |
| `Option<&T>` of a scalar or a record, as a parameter | `None` or a `T` |

Every value is checked before the program starts. A float crosses as its bits,
so it comes back exactly. A record is passed field by field, and only the
module's own class is accepted, not another with the same fields. The program
also reports each record's size, alignment and offsets; a prelinked program
that lays a record out otherwise is refused when it is loaded.
[families.rt](families.rt) has one of each, and this checks them:

```sh
RATTLE_PY_NATIVE="$HOME/rattle-native" python3 -B macos/python/test_families.py
```

Nested records and record arrays aren't in this mode's signatures.

### Buffers and output records

| Rattle parameter | Python argument |
| --- | --- |
| `&[T]` | a contiguous one-dimensional buffer of exactly `T`, such as `array.array`, a ctypes array or a `memoryview` |
| `&mut [T]` | the same, writable; its elements are replaced in place |
| `&mut S` for a record `S` | the module's `S` object; its fields are replaced in place |

A function may return nothing. Before the program starts, the bridge refuses
another element format or size, a read-only destination, a misaligned or
strided buffer, more than one dimension, and a mutable argument that shares
memory with another one. This is not shared memory: the elements are copied to
the program and back, at most 1,048,576 a buffer, and are written only after a
call that succeeded with a complete reply.

```sh
RATTLE_PY_NATIVE="$HOME/rattle-native" python3 -B macos/python/test_buffers.py
```

The child must print exactly one result line. The bridge caps combined
output at 64 KiB. Invalid output raises `ProtocolError`. A timeout stops the
child process group and raises `CallTimeout`, also a `TimeoutError`. The
default is 5 seconds per call. The build has a separate 30-minute limit.
The ARM64 runtime uses SIGILL for panic, so the bridge reports SIGILL as
`RattlePanic`. It cannot distinguish an unrelated illegal instruction.
Other signals and nonzero exits raise `RattleCrash`. Child diagnostics may
be included in exceptions. Calls do not share memory or globals.

## Package one module

For a standalone wheel, use a lowercase module name starting with a letter
and containing only letters, digits and single internal underscores.

```sh
python3 -m rattle_py wheel macos/python/scoreops.rt -o dist
```

Alternatively, generate the wrapper once and build it with the
[Linux ARM64 compiler and Mac linker](../README.md). These commands assume
a local image containing this checkout's compiler.

```sh
python3 -m rattle_py wrapper macos/python/scoreops.rt -o generated
python3 macos/cross.py --image MY_IMAGE generated/main.rt -o scoreops-program
python3 -m rattle_py wheel macos/python/scoreops.rt --executable ./scoreops-program -o dist
```

Use `rattle_py.load(path, executable="./scoreops-program")` for the same
prelinked route without packaging. The generated wrapper answers a protocol
probe with an ID derived from the exact source bytes. This detects a stale
wrapper. A trusted build is still required. A different executable could
print the expected ID.

The native wheel contains the program, signature information and an isolated
Python runtime. Packaging checks a thin arm64 Mach-O executable, its ad hoc
or stronger signature and its dynamic library paths. Only system library
paths are accepted. The macOS tag comes from the program's minimum OS version,
rounded up for a nonzero minor version. No compiler, Rattle installation,
checkout, network access or installation-time build is needed on a compatible
target.

```sh
python3 -m venv recipient
recipient/bin/python -m pip install --no-index --no-deps dist/scoreops-*.whl
recipient/bin/python -c 'import scoreops; print(scoreops.advance(7, 3))'
```

For a standalone package, import exceptions from `scoreops.runtime`.

## Verify

```sh
python3 -B -m unittest discover -s macos/python -v
```

The tests install into disposable directories with pip. A C compiler builds
a native protocol fixture. On Apple Silicon the test installs its wheel and
runs it with no site packages and an empty tool search path. With Rust
installed, a separate test checks the generated wrapper logic using a Rust
entry point. The LLVM tests compile the four `bitops.rt` functions, check the
guard's exit status and message, install the wheel and verify a successful
call after a panic with no tooling available. Only the test gated on
`RATTLE_PY_NATIVE` builds `scoreops.rt` with the native bootstrap. It also accepts `RATTLE_LIVE_NATIVE` for
a shared bootstrap installation.
