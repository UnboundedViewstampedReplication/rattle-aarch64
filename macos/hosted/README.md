# Experimental Darwin link of the full CLI

This experiment targets the 214-crate `compiler/cli/rattle` executable, including
its generated Rust bindings and AnTT. The native compiler build is **unverified**.
The local test exercises the arm64 bridge independently. A passing test alone
establishes neither a working CLI nor native proof checking.

## Why the Linux image cannot run here

[bootstrap/steps.sh](../../rattle/bootstrap/steps.sh) builds a static musl image
with a Linux allocator, an import table and Rust shims. The
[hosted linker](../../rattle/compiler/backend/aarch64/hosted/src/image.rt)
retains that image, appends an ELF program header table and the program's
three loadable segments, then adjusts the entry jumps. The
[Mac writer](../../rattle/compiler/cli/src/macos.rt) accepts exactly those
three program segments. Musl's loader, thread state and system calls would
also have to run under Darwin. Signing the combined ELF would solve none of
these requirements.

## Native experiment

Use a trusted checkout, Python 3.11+, Apple Silicon, Xcode command line
tools, Rust with edition 2024 and cached copies of the dependencies locked in
`antt/Cargo.lock`. Use the same checkout and revision for all inputs. On macOS
15 install LLVM's Darwin linker and set `RATTLE_LLD` as in
[the Mach-O driver](../macho.py). Build the
[bootstrap](../rebuild/README.md) and [full object set](../optimizer/README.md)
first. From the repository root, using a fresh output filename, run

```sh
python3 -B macos/optimizer/install.py "$HOME/rattle-rebuilt" "$HOME/rattle-handoff" \
  "$HOME/rattle-objects" --objects-only
python3 -B macos/hosted/native.py "$HOME/rattle-rebuilt" "$HOME/rattle-objects" \
  "$HOME/rattle-hosted"
```

The same command accepts output from `optimizer/stages.py` instead of
`rattle-objects`. Use the corresponding rebuilt prefix. The driver checks
the compiler and object digests and verifies the compiler's signature.
Only use trusted manifests, code and executables.

1. The native bootstrap links all 214 objects with `link --unproved --image`.
   [layout.py](layout.py) supplies an intermediate ELF layout for the exact
   `rattle.imports` table. No ELF is executed. The linker resolves the hosted
   entry and computes each import's distance below the program's base.
2. [rewrite.rt](rewrite.rt) calls the repository's existing Mac writer on
   the inner program. A new executable segment puts the resolved entry and
   Darwin GOT jumps at precisely those distances. The driver checks segment
   placement, permissions and ad hoc signature after linking.
3. Cargo builds a Darwin static library from the generated `antt.shims`,
   the repository's Rust facade and its AnTT crates. It works offline,
   checks registry versions and checksums, requires overflow checks and
   retains debug assertions for `antt-appendvec`. Darwin supplies allocation,
   libc and threads. The assembly handles the facade's narrow arguments and
   packs Darwin stack slots. Other ABIs and exported callbacks are outside
   this experiment.
4. [hosted.c](hosted.c) uses the existing shim and installs the syscall gate
   frame on each Rattle worker. The full command starts a worker even for
   `--help`. Rust threads continue to use Darwin directly.
5. The driver requires successful CLI help and verifies that the new CLI
   compiles a fresh baseline example whose Mac executable prints the expected
   greeting and exits successfully. Only then does it publish the signed
   executable. Even a successful run would leave proof checking, optimizer
   behavior and reproducibility of the full hosted executable untested.

## Independent tests

`python3 -B macos/hosted/test_hosted.py -v` checks malformed inputs and
the import layout. On Apple Silicon the test also compiles a Rust function,
assembles an independent arm64 guest, links and verifies a signed Mach-O,
passes two boolean arguments on the stack, starts a worker, issues a call
through the gate there and checks both success and failure statuses.
The fixture uses no Rattle compiler or AnTT. It needs no external crates.
