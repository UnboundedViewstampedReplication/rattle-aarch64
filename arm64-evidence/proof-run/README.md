# One complete fresh run of the arm64 proofs

Commit `78d511692e98cb11fa89a620b7aca5ad63889bd5`, 29 December 2026. **All 111 planned targets pass, all 661 proof
steps ran and nothing was reused.** 103 targets are tests; the other 8 are libraries without a planned test of their
own, which pass if they are built. Both builders' verdicts pass. No proof target of the AArch64 backend is excluded.
[run.tsv](run.tsv) has every step and every target.

| | |
|---|---|
| time | 2,710 s, one Bazel command, no retry |
| peak memory | 13.3 GB for its processes together, 10.4 GB for the largest one |
| disk | 55 GB |
| machine | a Linux arm64 container given 3 cores, on a Mac that ran other work |
| jobs and threads | Bazel's default jobs, up to 38 threads in a checker |
| builders | `baseline_driver/verified:verified_verdict_test` passed, `o3_driver/verified:verified_verdict_test` passed |

This record is the backend's own inventory. The shared targets of the compiler that an AArch64 build also proves
are not part of it.

## To repeat it

From `rattle/`, on arm64 Linux, in a git checkout of that commit:

```sh
P=../arm64-evidence/proof_runner.py REV=78d511692e98cb11fa89a620b7aca5ad63889bd5
python3 -B $P plan --jobs 1 --out /tmp/plan.json
python3 -B $P run --revision $REV --out /tmp/run --fresh --plan /tmp/plan.json --job 0
python3 -B $P verdict --revision $REV --plan /tmp/plan.json /tmp/run/record.json
```

**Judge the record with a later `proof_runner.py`.** The one in that commit counts a built library as not passed,
so it ends the run with `FAIL` and refuses the verdict although every test passes. The recorded run did that. The
same record, judged again by the corrected [proof_runner.py](../proof_runner.py) beside this file, is a
`full fresh pass`. Run the last command from a checkout that has the correction, on the same `record.json`.

## Why nothing was reused

`--fresh` starts Bazel with a new output base and these flags:

    --disk_cache= --remote_cache= --noremote_accept_cached --nocache_test_results --run_validations

with `--define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on`. The verdict says `full fresh pass` only if
the profile shows a process for every proof step and no test result was cached. Its lists of reused steps and reused
tests are empty, and every row of `run.tsv` says `ran`. The sources were the commit's before and after the run.

## The targets of the compiler before the port

[mapped.tsv](mapped.tsv) takes each proof target that the compiler had before the port and says what an arm64 build
proves for it, at commit `78d511692e98cb11fa89a620b7aca5ad63889bd5`: 340 rows, 300 tests and 40 libraries.

| | proved on arm64 | x86 only | gap |
|---|---|---|---|
| tests (300) | 286 | 6 | 8 |
| libraries (40) | 40 | 0 | 0 |

149 of the 326 proved rows ran in the complete fresh run above and 177 in further runs on the same commit, which
took the targets that its list did not have. None rests on a cached result alone. A test of a theorem or of a verdict
counts as passed only if the run's record has that proof step for the crate that it tests: the test itself passes as
soon as the crate is built. A library counts if a record has a step of it and no run refused it.

The column of unmatched dependencies names what stood under a target before the port and has no arm64 counterpart.

The 8 gaps:

- `build/theory/tests:rewrite_tests_test`: its contracts do not check against the shape that arm64's builder has.
- `build/objects:objects_test`: refused in the arm64 proof view, which does not lead it to the builder's proof.
- `codegen/common/refinement/tests:o3_refinement_tests_test`: rests on a witness over x86-64's registers, so its
  own proofs never ran. Its programs are x86-64 machine code.
- `codegen/optimizing/emission/tests:o3_emission_tests_test`: the same.
- `codegen/quick/tests:flat_tests_test`: rests on x86-64's vector lemmas, so its own proofs never ran. Some of its
  statements are about x86-64's machine and would have to be stated anew.
- `x86/assembler/tests:assembler_tests_test`: three of its claims are not proved on arm64; the behaviour is tested.
- `cli/rattle:rattle_verdict_test`: built without a verdict.
- `cli/verified:verified_verdict_test`: built without a verdict.

## Since that commit

All 8 gaps are closed. `mapped.tsv` stays as it was at that commit.

Each target below was run in the arm64 proof view, on arm64 Linux, all but the third
on the branch that became the named commit:

| Target | Passes since | How |
|---|---|---|
| `build/objects:objects_test` | `93b1cf114` | the arm64 view now leads it to the builder's proof |
| `build/theory/tests:rewrite_tests_test` | `316386f1a` | proofs for the shape that arm64's builder has |
| `cli/rattle:rattle_verdict_test` | `f79eeed57` | first run on arm64: 2,947 s, no result from a disk cache |
| `cli/verified:verified_verdict_test` | `30b42af86` | an arm64 form of the crate, below; one run with `cli/rattle`'s verdict again: 5,672 s, no disk cache |
| `codegen/quick/tests:flat_tests_test` | `fff1e2611` | an arm64 form of the crate, `aarch64/proofs/flat_tests`: 25 of 25 statements |
| `codegen/common/refinement/tests:o3_refinement_tests_test` | `056be1dd2` | an arm64 form, `aarch64/proofs/o3_refinement_tests`, over A64 sample code: 35 of 35 claims |
| `codegen/optimizing/emission/tests:o3_emission_tests_test` | `d606b0a45` | an arm64 form, `aarch64/proofs/o3_emission_tests`: 18 of 24 statements; 6 are about x86-64's stack and bytes and have no counterpart |
| `x86/assembler/tests:assembler_tests_test` | the commit that adds this row | the assembler's contracts promise what the three claims need, with AArch64's own proofs of the tests |

The verdict of `cli/rattle` is conditional, as its build file states for every target: it assumes the contracts of
the functions through which the compiler calls AnTT. `cli/verified` doesn't call AnTT, and its build file names no
axioms.

That run also found a fault of this port. `mac_executable`, which `08a37b317` added to the shared `cli/rattle` on
29 December, had no row in `specs/Allows.antt`, so the crate's theorem was refused in every view, the x86-64 one
included, until `f79eeed57`. The function's code did not change. The x86-64 view was not run again.

**What closed `cli/verified`.** Its theorem speaks of every program, and the arm64 backend's holds for a program without
the system calls that [PORT.md](../../rattle/compiler/backend/aarch64/PORT.md#system-calls-outside-the-theorem) names. The claim is upstream's, word for word. On
arm64 the compiler now drops what `main` and the statics don't reach, looks for those calls in what is left, and
refuses the program by the call's name if it finds one. So it refuses some programs that x86-64 compiles. The two
builders that read MIR, `baseline_driver` and `o3_driver`, do the same since `ab0f81f3d`: until then they also refused
a program that has such a call in code that nothing reaches. The x86-64 view was not run again.

As a control, the check was handed no crates in place of the ones that are kept. Then the theorem of
`aarch64/reached` is refused, at the clause that says that a program without a named call makes only covered calls.
The verdict needs that theorem.

No gap is left. On 30 December 2026 the changes since 0.4.0 were checked together, in an emptied workspace and with no
disk cache: 175 of 175 targets pass, both verdicts of the compiler among them. One of them,
`baseline_driver/tests/pruned:pruned_test`, first didn't build, for want of `#[unconfined]` in its two programs, and
passed in a second run with that added. No other file of the proofs differs between the two runs.

`fmla` by vector, added later that day, was checked in the same way: 184 of 184 targets pass in one run, in an emptied
workspace with no disk cache, both verdicts among them. Then the 72 other targets of `compiler/backend/aarch64` and of
O3's tests that depend on it passed in the same workspace. The ten replays of `aarch64/proofs/cat` weren't run again.

Three vector operations of O3, `pmaddwd`, `pmuludq` and `cvtdq2ps`, came the same evening, with no new trusted
instruction. The same 256 targets pass, 252 of them in one run of 65 minutes, in an emptied workspace with no disk
cache; the other four passed minutes earlier in that workspace. As controls, two planted errors in which the meaning
and the code agree on the same wrong result (the low products added twice, and unsigned in place of signed numbers)
pass the lowering's proof and are refused by O3's, which compares with the x86-64 operation. A third, a wrong lane in
the meaning of the even product alone, is refused by the lowering's proof. The ten replays weren't run again.

## The version of 0.4.0

Commit `bf062a81dfe4ea0f8c5108f9c29c287872e3704f`, 30 December 2026, on arm64 Linux. The later commits up to the
release change pages, records and Mac test scripts, and nothing that a proof reads.

1. `./bootstrap.sh`, unchanged and from an empty folder, builds the compiler in 2 h 46: its stages 4 and 5 are equal,
   112,054,960 bytes, SHA-256 `a091973a863e2bcfa501f8ce8255396d596642acefe4b2a058d99491007247bd`. No theorem covers
   that file.
2. With that compiler, in a cleaned workspace and with `--disk_cache=`, 12 of 12 tests pass in 3,299 s: `backend_test`,
   `flat_test` and `o3_driver_test`, the verdicts of `baseline_driver/verified`, `o3_driver/verified`, `cli/verified`
   and `cli/rattle` (conditional, as above), `cli_test`, `recursion:rattle_test`, `calls_test`, `notes_test` and
   `twins_test`. That is not the whole inventory of the first section, which was not run again.
3. The nine theorems of [release.tsv](release.tsv), checked again from their terms by `antt-core` with each of its two
   kernels: all pass, none rests on an axiom, and each kernel refuses the false claim. What they say is as recorded in
   [fingerprints](../../rattle/compiler/backend/aarch64/proofs/fingerprints/README.md).

## The version of 0.4.1

Commit `579d2d49d28f9c0946e343bcca74045b042b314f`, 30 and 31 December 2026, on arm64 Linux.

1. `./bootstrap.sh`, unchanged and from an empty folder, builds the compiler in 3 h 16: its stages 4 and 5 are equal,
   112,053,024 bytes, SHA-256 `4ac2a97954a7cc4d20c343b8c646ac7ce94e8cc121a29d381a4b7f4854ef9ac7`. No theorem covers
   that file.
2. With that compiler, in an emptied workspace and with `--disk_cache=`, 12 of 12 tests pass in 2,672 s, the same
   twelve as for 0.4.0. That time includes about three minutes in which the last step of the tests was paused for disk
   space. The whole inventory of the first section was not run again.
3. The ten theorems of [release-0.4.1.tsv](release-0.4.1.tsv), checked again from their terms by `antt-core` with each
   of its two kernels: all pass, none rests on an axiom, and each kernel refuses the false claim. The first run of these
   replays failed ten of ten with "No such file", because a disk cleaner of ours deleted `*.contracts.cache` folders
   while they ran, and the results here are those of the second run. The nine theorems of 0.4.0 are printed the same
   in this version. The fingerprints of what those statements unfold to weren't taken in this run, so this page
   doesn't say that they are equal, and the trusted processor text did change, by `fmla`.

## By obligation

The parts are those of [PORT.md](../../rattle/compiler/backend/aarch64/PORT.md#what-is-proved), which has the exact statements
and what each takes as given. A job count would say little, because one obligation can be many jobs, and many jobs only
support another.

| Part | Its tests | Result from |
|---|---|---|
| `assembler`, `virtual` (every x86-shaped instruction's lowering, the labels and the veneers) | 3 of 3 pass | 3 ran |
| `object`, `tables`, the table runtime, `adapters`, `hosted` | 4 of 4 pass | 4 ran |
| the linker, and the linking of the generator's output | 2 of 2 pass | 2 ran |
| the code generator: its contracts, and that it implements MIR | 2 of 2 pass | 2 ran |
| the processor, under the generator | 2 of 2 pass | 2 ran |
| the model of an AArch64 Linux process, and the last step to Linux | 1 of 1 pass | 1 ran |
| `runtime` | 1 of 1 pass | 1 ran |
| `runtime/theory`: the loading of a program (with or without veneers), the start code, the threads and the system calls | 1 of 1 pass | 1 ran |
| the joining theorem of the generator (`theory/final`) | 1 of 1 pass (from its hypotheses) | 1 ran |
| the compiler's own statement: what `codegen`'s `executable_for` returns for linked objects (`IsLinked`) is built from the program (`IsBuiltFrom`), and those bytes meet each claim that is proved of the program | 2 of 2 pass (for plain programs) | 2 ran |
| what the compiler builds beside others: the program that it checks, and the one whose files it writes | 2 of 2 pass (for plain programs) | 2 ran |
| the O3 generator's instruction list (`o3/asm`), and parts of its rules | 2 of 2 pass | 2 ran |
| the baseline builder: a program that reads a file of MIR and writes its executable | 1 of 1 pass | 1 ran |
| the O3 builder, the same with the O3 generator | 1 of 1 pass | 1 ran |
| the code that the dev (`quick`) generator writes | 5 of 5 pass | 5 ran |
| `build`, which the CLI calls: the bytes that it returns are built from the crates that it was given | 1 of 1 pass | 1 ran |

## By proof step

| Step | Ran | Reused | Seconds, summed |
|---|---|---|---|
| proof libraries | 32 | 0 | 312 |
| contract checks | 216 | 0 | 6,124 |
| typing checks | 198 | 0 | 3,520 |
| theorems of crates | 207 | 0 | 9,623 |
| whole programs (the two builders) | 2 | 0 | 253 |
| folders of the logic's own modules | 6 | 0 | 248 |

Steps run side by side, so their sum, 20,079 s, is far above the run's 2,710 s. 315 of the steps are those of a
planned target; the other 346 are dependencies that no planned target names.

## Against the earlier inventory

The record before this one, of `d38e10c537917154eb92dbdff0ef4d6e04c4456f`, listed 115 tests, all reused. This one has
111 targets. By target:

- **8 are programs that run unit tests**, not proofs, and are not planned: `coverage_tests_run`, `x64_assemble_run`,
  `o3_emit_run`, `plain_tests_run`, `flag_tests_run`, `shift_tests_run`, `a64_encode_run`, `assembler_tests_run`.
- **1 compares lists of files**: `aarch64:twins_test`.
- **8 are shared targets outside the backend's folder**, which this record does not cover:
  `abi/tables/linking:table_linking_test`, `abi/tables/recipes:recipes_test`, `codegen:codegen_test`,
  `codegen/tests:codegen_tests_test`, `codegen/optimizing/pipeline:o3_pipeline_test`,
  `codegen/optimizing/worker:o3_worker_test`, `codegen/optimizing/theory/back/alloc/tests:merged_tests_test`,
  `object:object_test`.
- **6 are now named by their library**, not by the library's `_test`, which passes if the build does:
  `abi/tables/cache`, `abi/tables/model`, `abi/tables/runtime`, `refinement/function`, `refinement/threads`,
  `tables/assembly`.
- **2 libraries are new to the list**: `refinement/function/tests`, `refinement/macrun/profile`.
- **11 tests are new**, in folders that the earlier commit did not have: `adapters/run:a64_call_run_test`,
  `admission:admission_test`, `mac_adapters:mac_adapters_test`, `macos/writer:macho_writer_test`,
  `relocatable:relocatable_object_test`, and under `proofs/refinement` `declared`, `macfair`, `macho_witness`,
  `macquick`, `macrun` and `macrun_theorem`.

## Planning parallel jobs

**The run above, predicted and observed.** It had one job. Its plan was weighed by the timing of an earlier run that
covered little of the list (35 targets timed, 1 from a reused step, 75 with no timing): 2,669 s predicted, 2,710 s
observed. The closeness is chance, as the next figures show.

**Plans from this record** (`plan --jobs N --timing /tmp/run/record.json`):

| Jobs | 1 | 2 | 3 | 4 | 6 |
|---|---|---|---|---|---|
| longest job, predicted | 9,349 s | 4,675 s | 3,130 s | 2,359 s | 1,585 s |

**These are predictions that no run has observed.** No parallel plan was run, and no GitHub workflow runs these
proofs. Read them with two limits. A prediction sums step times that run side by side, so it is far above the wall
time (9,349 s against 2,710 s for one job). And it counts only each target's own steps: each job also has to build
the dependencies that it needs, on each machine again. 109 targets have a timing; the two verdict tests have none,
because their step is their program's, and count as the median, 44 s, where the two steps took 131 s and 122 s.
The last column of `run.tsv` is the 2-job plan (55 and 56 targets).

The plan deals each target to exactly one job, the slowest first; reused steps are weighed apart, by their own short
time. [proof_runner_test.py](../proof_runner_test.py) checks that every target is dealt once, also with timings that are
absent or wrong.

## The same terms, checked twice more

Three theorems were given as finished terms to `antt-core`, with `--kernel new` and with `--kernel proved`. Both print the same
statement and no axiom, and both refuse a claim that the theorem proves an empty type. The terms are those of commit
`67eaa99b0e75406d820ac358c8ccccea11c5c931`.

| Theorem of | Target | Term | `new` | `proved` | Axioms | Manifest |
|---|---|---|---|---|---|---|
| baseline driver | `baseline_driver:baseline_driver` | 23,943 files, 2.5 GB | 27 s | 41 s | none | [replay-baseline.json](replay-baseline.json) |
| dev generator (quick) | `proofs/flat:flat` | 42,209 files, 4.2 GB | 47 s | 70 s | none | [replay-quick.json](replay-quick.json) |
| O3 generator | `proofs/codegen/optimizing:o3` | 33,995 files, 2.9 GB | 29 s | 44 s | none | [replay-o3.json](replay-o3.json) |

Each says that one crate meets its contracts in any program where the crates below it meet theirs. The two kernels are not
independent: one was ported from the other.

## Which source each proof read

This was measured on the earlier commit `d38e10c537917154eb92dbdff0ef4d6e04c4456f` and not repeated for the run above.
There `manifest.py` compared the files that the compiler is compiled from with those that 112 tests read, by SHA-256
(PORT.md, "The compiler's source manifest"). Of the 227 crates, 186 are compiled from bytes that a proof
read, among them all 532 files that AArch64 replaces.
The other 41 are in the front end, the prover, the command line and three crates of the backend. AArch64 replaces no file of
theirs, and none of those tests covers them:

`antt/accepted:accepted`, `antt:antt`, `antt:antt.shims`, `backend/build/objects:objects`, `backend/link/prune:link_prune`, `backend/link/versions:link_versions`, `body:body`, `borrowck:borrowck`, `cli/header:file_header`, `cli/rattle:rattle.crate`, `cli/rattle:rattle.shims`, `cli/source-hash:compiler_source`, `cli/sparse:sparse_file`, `cli:cli`, `driver/files:files`, `driver:driver`, `elaborate:elaborate`, `engine:engine`, `interpreter:interpreter`, `known:known`, `lower/order:field_order`, `lower:lower`, `proving/derivation:derivation`, `proving/descriptions:descriptions`, `proving/drafts:drafts`, `proving/goals:goals`, `proving/known-logic:known_logic`, `proving/levels:levels`, `proving/logic-hashes:logic_hashes`, `proving/proof-terms:proof_terms`, `proving/prover:prover`, `proving/quote:quote`, `proving/statements:statements`, `proving/validation:validation`, `resolve:resolve`, `syntax/expand:expansion`, `syntax:syntax`, `traits/held:held`, `traits:traits`, `typeck:typeck`, `types/lang_items:lang_items`.

## Columns of run.tsv

The file has two blocks.

- **Steps.** `how` is `ran` for a check that the run made (`reused` would be an answer from Bazel's cache, and `kept` one
  that the machine still had). `modules in the folder`: the `.antt` files next to the target. `axioms allowed`: what the
  target's rule lets the checker accept; an empty cell means none. `seconds`: the duration of the step.
- **Targets**, after `# targets`. `result` is `PASSED` for a test and `built` for a library. `own steps` and
  `own step seconds` are those of the target and of the crate that it tests, not of its dependencies.

The log of the run is left out: `run.tsv` has its results.

## Running, planning and judging a run

[proof_runner.py](../proof_runner.py) runs proof targets and keeps what `proof_run.py` cannot see. From `rattle/`, on Linux,
in a git checkout:

```sh
P=../arm64-evidence/proof_runner.py REV=$(git rev-parse HEAD)
python3 -B $P plan --jobs 1 --out /tmp/plan.json                       # every proof target, once
python3 -B $P run --revision $REV --out /tmp/run --fresh --plan /tmp/plan.json --job 0
python3 -B $P verdict --revision $REV --plan /tmp/plan.json /tmp/run/record.json
```

- **A record** (`record.json`) has, for each Bazel command, its duration, the peak memory of its processes together and of the
  largest one, the threads of the checker and the jobs; for each proof step whether it ran or was reused, its duration and its
  action's key; and whether the sources were the revision's before and after.
- **Memory.** If every failed step of a command ran out of memory (it was killed, or says that it could not allocate), there is
  one more try, with a new Bazel server, one job, and one checker thread for those crates
  (`--define=proof_one_thread=`, which leaves the other steps' keys as they were). The first failure stays in the record. A
  refused proof is not retried, and a second failure ends the run. `--kill-over MB` makes the failure: the runner kills a
  checker that grows past it (`--kill-both`: in both tries).
- **The verdict** is refused if the tests in [proof_runner_test.py](../proof_runner_test.py) fail, a planned target has no
  passing result, a record is of another revision, or its sources differed. It says `full fresh pass` only if `--fresh` was
  given, every step ran and no test result was cached. A reused step is listed with its key, and with the run and commit that
  proved it if a record given with `--origin` has that key, else `unknown`. A step that Bazel still had in the workspace
  (`kept`) has no key.
- **The plan** deals each target to exactly one job, the slowest first by the timing records given with `--timing`. Reused
  steps count by their own short time, after those that ran, and a target with no usable time counts as the median. The
  predicted time of a job is the sum of the steps of its targets, without their dependencies. For the same steps it is an
  upper bound, as steps run side by side: in one trial of four small crates in two jobs, the
  longest was predicted at 27 s and took 8 s.
