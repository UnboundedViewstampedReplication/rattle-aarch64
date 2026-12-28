# Reading BUILD files without Bazel

`build_reader.py` reads which crates a target takes, with their dependencies and files, from the BUILD
files and their default selections. It takes the platform to be AArch64 Linux. A rule that it doesn't
know, in a BUILD file that it reads, is refused.

    python3 -B arm64-evidence/build_reader.py //compiler/cli/rattle:rattle
    python3 -B arm64-evidence/build_reader.py //:program --workspace rattle/tests/outside

`compare_build.py` takes the same arguments, runs `bazel cquery` and compares, crate by crate, the
dependencies, the sources, specs and proofs as declared, the logic and the twin. It needs Bazel and
runs on AArch64 Linux. It passes for both targets above: the compiler's command (219 crates) and a
program of another module (8 crates). With `--define=a64_logic=on --define=a64_assembler=on
--define=a64_quick=on` it passes for the compiler's command (226 crates) and for
`//compiler/backend/aarch64/proofs/refinement/macrun:macrun` (49 crates).

Limits: the AnTT libraries under a logic are listed but not compared. Files that a command or a module
extension makes are named, not made. Test targets are not read. Nothing is built.
