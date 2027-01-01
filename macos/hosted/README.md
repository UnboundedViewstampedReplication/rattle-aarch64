# Experimental Darwin link of the full CLI

This experiment targets the 218-crate `compiler/cli/rattle` executable, including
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
tools, rustup with the dated nightly in [AnTT's toolchain file](../../antt/rust-toolchain.toml)
already installed, and cached copies of the dependencies locked in
`antt/Cargo.lock`. The driver uses `rustup run` without installation and refuses
a floating toolchain channel. Use the same checkout and revision for all inputs. On macOS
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

1. The native bootstrap links all 218 objects with `link --unproved --image`.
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

## Compare two signed hosted CLIs

Start from an existing native prefix and trusted Linux handoff with the
optimizer sources. Use three new destinations. The first two commands can
also run independently of the hosted toolchain.

```sh
python3 -B macos/rebuild/native.py "$NATIVE_PREFIX" "$HANDOFF" "$REBUILT_PREFIX" --keep-first
python3 -B macos/optimizer/stages.py "$REBUILT_PREFIX" "$HANDOFF" "$OPT_PREFIX" --keep-first
python3 -B macos/hosted/reproduce.py "$REBUILT_PREFIX" "$OPT_PREFIX" "$HOSTED_PREFIX"
```

The two `--keep-first` options save each independent first build under
`first/`. The third command checks the 656 inputs of each full build against
`stages.json` and rejects file aliases between builds. Each stage uses its
own signed bootstrap, full objects, Rust workspace, Cargo target directory
and generated bindings. Cargo applies the release's `trim-paths = "all"`
at compile time. The comparison reads every byte of both signed files,
including UUIDs and signatures, without filtering. It also checks the
toolchain, help output and generated hello assembly and binary digests.

Only `hosted.json` with `status` equal to `passed` records a successful
hosted comparison. The script saves each successful smoke-tested CLI under
`stage1/rattle` or `stage2/rattle`. A failure leaves earlier outputs in place,
records the failed step and returns an error. An interrupted attempt can
leave an incomplete report. A failure during input checks creates no hosted
directory. Start the next attempt in another new directory. The earlier
bootstrap and optimizer reports remain independent of this experiment.

A match covers the two hosted outputs built by the two **bootstrap**
compilers on that host. It cannot establish that the full CLI builds
itself, that its proof checker works or that different hosts agree. Rust
archive digests are recorded for diagnosis only.

## A hosted CLI linked without Apple's tools

```sh
python3 -B macos/hosted/relink.py check "$GENERATION" "$LIBRARY" "$KIT/share/rattle" "$NEW"
```

`rattle-native --hosted` makes a signed hosted compiler from the image that
`link --image` wrote and a prelinked runtime. The Rust bridge is not linked
into it: it is a dylib next to it, whose functions the runtime binds.
`relink.py pin` makes both once from `librattle_host.a`, with clang, so the
bridge's own link is Apple's, and so is the runtime's. It records their
SHA-256, and `relink.py link` refuses any other file. A link runs only the
generation's compiler and the pinned `rattle-native`, with an empty `PATH`.

`check` links twice and wants equal bytes, verifies the signature, has the
result build and run hello, refuse a program with a type error and check the
whole logic, which AnTT does behind the bridge, and wants a refusal without
the dylib, and from `codesign` and the link step with one byte of it changed.
It doesn't compile the compiler's crates again.

```sh
python3 -B macos/hosted/relink.py generations "$NEW/one/rattle" "$BUNDLE" \
  "$VENDOR" "$KIT/share/rattle" "$OUT"
```

`generations` does. The given compiler, which `link` wrote, compiles the
checkout's compiler crates, and the internal writer links their objects
against a bridge built from the same checkout: generation 2. Generation 2 does
the same and gives generation 3. Both get the controls of `check`, and their
signed files have to be equal byte for byte. `BUNDLE` has the three generated
crates ([rebuild](../rebuild/REGENERATE.md)), `VENDOR` AnTT's crates.

The bridge for those crates' shims is linked by Apple's linker, as is the
prelinked runtime. The CLI doesn't check the dylib's hash when it starts. No
theorem covers the compiler, the writer or the files. The two equal generations
were made on macOS 27.3, M2 Max, of the 221 crates of commit f7bb1aebf, and not
again since.

## Independent tests

`python3 -B macos/hosted/test_hosted.py -v` checks malformed inputs and
the import layout. On Apple Silicon the test also compiles a Rust function,
assembles an independent arm64 guest, links and verifies a signed Mach-O,
passes two boolean arguments on the stack, starts a worker, issues a call
through the gate there and checks both success and failure statuses.
The fixture repeats the complete build and compares the two signed files.
It uses no Rattle compiler, AnTT or external crates. Its direct Rust build
uses the installed default `rustc`, independent of the hosted toolchain.

`python3 -B macos/hosted/test_reproduce.py -v` checks the driver with
substitute files. It exercises missing smoke evidence, a one-byte mismatch,
a failed second stage and the pinned offline Cargo command.
