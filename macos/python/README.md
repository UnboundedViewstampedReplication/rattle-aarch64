# Call a Rattle module from Python

The bridge runs one local executable per function call. Calls accept booleans
and fixed-width integers. Python checks names, arity, argument types and ranges
before starting the child. Use trusted code. Process isolation lets Python
survive a panic or a crash. It does not sandbox file access or other effects.

## Install the bridge

Use Apple Silicon macOS, Python 3.9 or later and pip with PEP 517 support.
The bridge and its wheel backend use the Python standard library. Run from
the checkout root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install --no-index --no-deps --no-build-isolation ./macos/python
```

For source compilation, install [this checkout's native bootstrap](../bootstrap/README.md)
and Apple's command line tools. Set the paths before starting Python.

```sh
export RATTLE_PY_NATIVE="$HOME/rattle-native"
export RATTLE_PY_DRIVER="$PWD/macos/bootstrap/build.py"
```

## Load source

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
python3 -B macos/python/test_python.py -v
```

The tests install into disposable directories with pip. A C compiler builds
a native protocol fixture. On Apple Silicon the test installs its wheel and
runs it with no site packages and an empty tool search path. With Rust
installed, a separate test checks the generated wrapper logic using a Rust
entry point. Only the test gated on `RATTLE_PY_NATIVE` compiles the original
Rattle module and tests its wheel. It also accepts `RATTLE_LIVE_NATIVE` for
a shared bootstrap installation.
