# Rattle ARM64 on Apple Silicon

This independent preview builds a program with this fork's ARM64 Linux compiler.
Apple's tools then assemble and sign it. The program runs on a Mac without
Docker. The compiler still needs Linux. The runtime implements a subset of
the Linux interface using Darwin calls. **No proof covers a Mac executable.**
Use trusted sources, compilers and images only.

[Build the experimental bootstrap compiler](bootstrap/README.md) to try the
standalone baseline path. Its Linux stage builds a small compiler and a matching
library. The Mac stage must pass a native compilation test before installation.
That compiler does not include the prover or optimizers.

## First program

From the checkout root on Apple Silicon with macOS 15 or newer, Python 3 and
Xcode command line tools, use a local ARM64 Linux Docker image containing
[this fork's compiler](../ARM64.md#build-the-compiler-and-run-hello) on its PATH.

```sh
python3 macos/cross.py --image MY_IMAGE macos/hello.rt -o hello --run
```

Replace `MY_IMAGE` with the local image name. No image is published or pulled.
The build disables container networking. Supply `--compiler /path/in/image/rattle`
if the compiler is outside PATH. The tool mounts your project and the standard
library read only. Keep unrelated files out of the project directory.
The expected output is `Hello from ARM64`. Each build requires a new output path.

With a separate ARM64 Linux machine, run this from its copy of the checkout.

```sh
python3 macos/cross.py --compiler ./rattle/build/rattle macos/hello.rt -o hello.s
```

Transfer `hello.s` to the Mac. From the same source revision, run

```sh
python3 macos/cross.py hello.s -o hello --run
```

## Projects and checks

Use `macos/hello.crates` in place of the single source file for a project.
Each line gives a crate name, relative root and dependencies. Put dependencies
first and the application last. The wrapper supplies core and the library graph.
Use `python3 macos/cross.py --help` for the supported compiler modes.

Use `python3 macos/compare.py --help` for dual and triple execution and comparison
with Rust. Only use deterministic programs without side effects. Additional runs
repeat all effects. The tool checks stdout, stderr and exit status. It reports
disagreements even when two of three executions agree.

The following tests require no Linux compiler. The [runtime tests](../rattle/compiler/backend/aarch64/macos/)
need local socket binding. Pass `--offline` to that command to omit networking.

```sh
python3 -B macos/test_cross.py
python3 -B macos/test_compare.py
python3 rattle/compiler/backend/aarch64/macos/test-runtime.py
python3 macos/status.py
```

[Acceptance checks](coverage.tsv) cover both implemented and planned features.
The last command summarizes [recorded results](evidence.tsv). It does not execute
the tests. The cross-build tests check command construction and link an assembly
fixture, without claiming a fresh compiler bootstrap.
