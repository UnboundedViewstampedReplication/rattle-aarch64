# The assumption verdict on x86-64 Linux

[tests/programs/assuming](../../rattle/tests/programs/assuming) calls foreign functions whose
contracts its verdict takes as axioms. [The workflow](../../.github/workflows/assuming-x86.yml)
checks out one pinned revision, builds the compiler from it on an x86-64 Linux runner
([build.sh](build.sh), stages 0 to 3 of the bootstrap), and runs the program and every variant of it
([check.sh](check.sh)). Its report names the revision, the stage, the compiler's digest and each
outcome: the program's own tests, each variant that has to prove, and each that has to fail for its
own reason. It fails if a case is missing.

```sh
bash arm64-evidence/assuming-x86/build.sh SOURCE COMPILER
bash arm64-evidence/assuming-x86/check.sh SOURCE COMPILER REPORT
```

They need x86-64 Linux with 16 GB of memory, rustup, gawk, gcc and Bazelisk, and take hours.

[Run 52284587881](https://github.com/parasxos/rattle-arm64/actions/runs/52284587881) of 28 December
2026 passed at `0b86aec30`: stage 3, compiler digest `13f99abd1479b23a…`, the program's 3 tests, and
its 36 variants, of which 12 prove and 24 are refused. The run lists each by name.

Limits: this is about the x86-64 build. It doesn't establish anything about a Mac theorem or an
ARM64 executable. The stage 3 compiler isn't compared with a stage 4 and 5 pair.
