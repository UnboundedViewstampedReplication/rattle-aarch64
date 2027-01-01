# ARM64 Linux preview 2 results

Updated 26 December 2026 · [Build instructions](ARM64.md) · [Proof assumptions](ARM64.md#trusted) · [Backend status](rattle/compiler/backend/aarch64/PORT.md)

## A proof tied to the bytes of cat

Both AnTT checker cores accepted a statement about the same **135,168-byte AArch64 Linux executable**. Each checked 1,511,155 items. Each reported no axioms for `F0.final` and `Program.theorem`. The 16,896 words in the statement matched the file. Both cores rejected each of three changes, a flipped bit, a different main function and a missing static.

[Selected checker output for cat](arm64-evidence/cat-both.txt) · [Proof driver](rattle/bootstrap/aarch64/mini/) · [Program](rattle/tests/programs/cat/)

The claim covers what the program writes and when it may report success. Every byte it writes comes from the input in order. Success requires copying all the input. The program could still stop early, crash or run forever.

A small generator evaluated inside the checker produces these bytes. The proof assumes the processor and Linux models, 4 KiB pages and stronger memory ordering than ARM guarantees. It relies on the checker, native arithmetic and the steps that produce and compare the file. The stricter core's own soundness proof is unpublished and has not been independently checked here. **This result gives no guarantee for arbitrary executables produced by `rattle build`.**

| Program | Cores checked | Executable SHA-256 |
| --- | --- | --- |
| [cat](arm64-evidence/cat-both.txt) | `new`, `proved` | `81762d7af15d17ed351fe603dfc459ba7087c1554862abc0bbe4d5d10b6ad5b3` |
| [ended](arm64-evidence/ended.txt) | `new` | `f7e3272bac375515100d9479a42294c883edd91de5d207e2ba08913bd2125946` |

The second program, [ended](rattle/tests/programs/ended/), attempts to write a newline and closes its output session. Its own statement matched the file and the default core rejected all three changes. A separate execution test of `cat` recorded 617 passes, one expected difference and zero unexpected differences.

### Repeat the check

Follow the [ARM64 Linux build instructions](ARM64.md#build-the-compiler-and-run-hello). From `rattle/`, use fresh output directories. Both runs of the generator name their output file `cat`.

```sh
mini=bootstrap/aarch64/mini
"$mini/run.sh" out-cat
"$mini/final.sh" check-new out-cat
KERNEL=proved "$mini/final.sh" check-proved out-cat
"$mini/run.sh" out-ended ended
"$mini/final.sh" check-ended out-ended ended
sha256sum out-cat/cat out-ended/cat
```

Look for matching hashes for the statement and file, followed by refusals for `piece`, `main` and `dropped`. The [separate baseline theorem](rattle/compiler/backend/aarch64/proofs/cat/) assumes that a file meets `IsBuiltFrom`. Establishing that premise for a particular baseline file remains open.

## Compiler bootstrap

On 26 December 2026, a clean ARM64 Linux build from AnTT produced **the same compiler, byte for byte**, as the build seeded with an existing Rattle compiler on 25 December. Both builds used the [tested source tree](#which-revision-was-checked). The clean build ran [`./bootstrap.sh`](rattle/bootstrap.sh) without a compiler argument. The script compared the entire stage 4 and stage 5 directories and exited successfully. A separate `cmp` check matched the installed compiler against the seeded stage 5 executable.

| Compiler | Bytes | SHA-256 |
| --- | ---: | --- |
| Clean and seeded builds | 111,767,536 | `9235077e64f4aab5c26feed4b6d6d041c9ae7355758e862cfd0eacd89db075ce` |

[Build output and file differences](arm64-evidence/bootstrap.txt) · [Build instructions](ARM64.md#build-the-compiler-and-run-hello)

This check establishes reproducibility for these two runs. It gives no proof of compiler correctness or of the executables the compiler generates.

## Shared compiler tests

On 25 December, **271 of 271 selected Bazel tests passed** on ARM64 Linux using the seeded compiler. The selection covered changed shared code outside `compiler/backend/aarch64` with `--define=a64_twins=none`. It included 264 theorem tests and 7 program verdict tests. Two batches stopped at a disk space limit and passed on retry. Bazel reused 15 test results from the first attempt and some cached build actions.

For the `rattle` command line program, the checker verified that its intermediate representation (MIR) for `aarch64-linux` satisfies the contract of `main`, conditional on 141 axioms about the `antt::facade` interface.

The [test record](arm64-evidence/shared.txt) lists the 271 results and 20 additional binary targets without a theorem test. To repeat the selection in batches from `rattle/` after building the compiler, run

```sh
awk '/^\/\// {print $1}' ../arm64-evidence/shared.txt | xargs -n 16 bazel test --define=a64_twins=none
```

The [stage 1 backend check on `hello`](rattle/bootstrap/backend-aarch64/tests/run.sh) stopped before giving a verdict. The ARM64 build theorem test (`//compiler/backend/aarch64/proofs/build:backend_test`) and [page size tests](rattle/compiler/backend/aarch64/link/tests/page_sizes.sh) did not run on this tree. At that revision, whole-program code generation proofs for the optimizer and development generator were open. `proofs/flat:flat_test` has since proved the code that the development generator writes ([PORT.md](rattle/compiler/backend/aarch64/PORT.md#what-is-proved) has what is proved and what is open).

## Other test results

| Selected Bazel suites | Passed | Detail |
| --- | ---: | --- |
| Backend proof and consistency checks | 81/81 | 80 executed, one cached |
| Optimizer tests | 36/36 | All executed |
| Development generator tests | 53/53 | All executed |
| Instruction encoding tests | 7/7 | All executed |
| Command line tests | 3/3 | All executed |

[Target names and Bazel summaries](arm64-evidence/bazel.txt) are excerpts from these five runs. Some targets overlap across suites, so the counts cannot be added.

A separate randomized memory test compared 80,000 results across 100 seeds with no disagreements. The optimizer handed three functions to the baseline generator. Testing can reveal disagreements even when no proof is available.

## Which revision was checked?

The Linux runs above used sources from Git tree `10ebbad580077c1caa326eeae384da92e3aa31d9`. The clean build omitted `antt/mathlib`. All 48,928 regular files compared in the build directory matched the tested revision. The [Preview 2 tag](https://github.com/parasxos/rattle-arm64/tree/v0.1.0-arm64-preview.2) differs in 15 documentation, evidence and helper files. All 51,431 Rattle and AnTT source entries match, as does `rattle/bootstrap.sh`. The clean build and shared tests have not been repeated on a checkout of the tag. To compare their Git modes, blob IDs and paths from a checkout at the repository root, run

```sh
git ls-tree -r HEAD | LC_ALL=C grep -E '\.(antt|rt)$' | sha256sum
# 1f8a43fe5d16ff39285bf0bd303685e771a6dab6313d84bdbe259fe3ddf3a5a2
```

On the release tree, `python3 check-arm64.py --llvm` checked generated copies for 14 crates, 301 system call entries and 100 runtime instruction and constant comparisons. All 365 recorded instruction words matched LLVM after linking. This local consistency check runs no proofs.

## Earlier application test with public collision data

A separate ARM64 Linux compiler build (SHA-256 prefix `35322afb0923dcc8`) ran an educational example with `-O3 --unproved`. Uproot read the ROOT files. Rattle selected lepton pairs and computed invariant masses. Independent calculations agreed on all 391 electron pairs and 38 muon pairs, with maximum absolute mass difference below 5.1 × 10⁻¹³ GeV.

The two selections used ATLAS Collaboration open data for education, [2016 two-lepton data](https://opendata.cern.ch/record/15003) and [2016 four-lepton data](https://opendata.cern.ch/record/15005). This small numerical comparison makes no claim about physics performance, compiler correctness or speed. The analysis and event data are outside this source release.
