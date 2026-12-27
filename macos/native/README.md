# Native single-file builds

On Apple Silicon with macOS 26 or newer, use the installed kit on one
standalone Rattle source file. Pick an unused output path. Use `--run`
only with trusted code. The program inherits its caller's working directory
and standard streams. Arguments after `--` go to the program.

```sh
"$PREFIX/bin/rattle-native" hello.rt -o hello --run
printf '42\n' | "$PREFIX/bin/rattle-native" score.rt -o game --run -- win
```

The example inputs are [hello.rt](../hello.rt) and
[live/main.rt](../live/main.rt), copied as `score.rt`. The latter prints
`52`. The driver copies only the input into a private build directory as
`main.rt`. It uses the kit's adjacent `bin/rattle-bootstrap` and `lib/` to
compile a baseline object and link it with the seven standard crates.
The compiler is the only program the driver invokes before an optional run.
There is no Python, shell, SDK, external assembler, external linker or
external code signing command in a user build.

## Linker scope

The compiler emits its own AArch64 position-independent image using
`link --unproved`. The native linker reads that private intermediate, copies
the three loadable regions, translates system calls inside function symbols
and preserves embedded data between functions. Gate conventions follow
[macos.rt](../../rattle/compiler/cli/src/macos.rt). The linker lays out
read-only data, executable code and writable data in separate Mach-O
segments, reserves zero-filled memory virtually and relocates the runtime's
link-edit tables. It creates a new UUID and ad hoc SHA-256 CodeDirectory
for each output. This supplies local execution signatures. No Developer ID
or notarization is involved.

This path supports the kit's Rattle layout only. A source or intermediate
can be at most 64 MiB, the initialized guest must fit in 64 MiB and the
guest including static data must occupy less than 1 GiB. Unsupported image
layouts and insufficient space for system call stubs fail before publication.
The output filesystem must support hard links. For nearby modules,
`.crates` projects or alternate backends use the corresponding project
builder. No theorem covers this translation, runtime or final executable.

## Kit producer and replay

From the repository root, prepare a matching bootstrap prefix with
`bin/rattle-bootstrap` and `lib/`. The producer needs Apple developer
tools to compile the native driver and embed the unsigned first-party
runtime once. The build adds only `bin/rattle-native` and refuses to replace
an existing driver.

```sh
sh macos/native/build.sh "$PREFIX"
sh macos/native/test.sh "$PREFIX"
```

The replay uses an empty search path during user builds, compares repeated
outputs, runs both programs, verifies error handling and separately checks
the signatures and deployment targets with Apple tools. The deployment
target records the intended minimum and does not by itself establish
execution on that release.
