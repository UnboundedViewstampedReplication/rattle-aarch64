# One recorded run of the arm64 proofs

[run.tsv](run.tsv) is one row for each proof step and each test of commit `d38e10c537917154eb92dbdff0ef4d6e04c4456f`.
**115 of 115 tests pass.** 0 ran in these runs and 115 are answers that Bazel reused from earlier runs with
the same inputs and tools. The runs were on arm64 Linux machines, with the options
`--define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on`.

## By obligation

The parts are those of [PORT.md](../../rattle/compiler/backend/aarch64/PORT.md#what-is-proved), which has the exact statements and
what each takes as given. A job count would say little, because one obligation can be many jobs, and many jobs
only support another.

| Part | Its tests | Result from |
|---|---|---|
| `assembler`, `virtual` (every x86-shaped instruction's lowering, the labels and the veneers) | 3 of 3 pass | 3 reused |
| `object`, `tables`, the table runtime, `adapters`, `hosted` | 4 of 4 pass | 4 reused |
| the linker, and the linking of the generator's output | 2 of 2 pass | 2 reused |
| the code generator: its contracts, and that it implements MIR | 2 of 2 pass | 2 reused |
| the processor, under the generator | 2 of 2 pass | 2 reused |
| the model of an AArch64 Linux process, and the last step to Linux | 1 of 1 pass | 1 reused |
| `runtime` | 1 of 1 pass | 1 reused |
| `runtime/theory`: the loading of a program (with or without veneers), the start code, the threads and the system calls | 1 of 1 pass | 1 reused |
| the joining theorem of the generator (`theory/final`) | 1 of 1 pass (from its hypotheses) | 1 reused |
| the compiler's own statement: what `codegen`'s `executable_for` returns for linked objects (`IsLinked`) is built from the program (`IsBuiltFrom`), and those bytes meet each claim that is proved of the program | 2 of 2 pass (for plain programs) | 2 reused |
| what the compiler builds beside others: the program that it checks, and the one whose files it writes | 2 of 2 pass (for plain programs) | 2 reused |
| the O3 generator's instruction list (`o3/asm`), and parts of its rules | 2 of 2 pass | 2 reused |
| the baseline builder: a program that reads a file of MIR and writes its executable | 1 of 1 pass | 1 reused |
| the O3 builder, the same with the O3 generator | 1 of 1 pass | 1 reused |
| the code that the dev (`quick`) generator writes | 5 of 5 pass | 5 reused |
| `build`, which the CLI calls: the bytes that it returns are built from the crates that it was given | 1 of 1 pass | 1 reused |

## By proof step

| Step | Ran | Reused |
|---|---|---|
| proof libraries | 0 | 25 |
| contract checks | 0 | 206 |
| typing checks | 0 | 188 |
| theorems of crates | 0 | 198 |
| whole programs (the two builders) | 0 | 2 |
| folders of the logic's own modules | 0 | 6 |

## Left out of the runs

None: every proof target of the AArch64 backend is in the record.

What no theorem covers is in PORT.md, "What is open" and "System calls outside the theorem". The compiler as a whole and the two
builders' own machine code are among it.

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

`manifest.py` compared the files that the compiler is compiled from with those that 112 of these tests read, by SHA-256
(PORT.md, "The compiler's source manifest"). Of the 227 crates, 186 are compiled from bytes that a proof
read, among them all 532 files that AArch64 replaces.
The other 41 are in the front end, the prover, the command line and three crates of the backend. AArch64 replaces no file of
theirs, and no test of this record covers them:

`antt/accepted:accepted`, `antt:antt`, `antt:antt.shims`, `backend/build/objects:objects`, `backend/link/prune:link_prune`, `backend/link/versions:link_versions`, `body:body`, `borrowck:borrowck`, `cli/header:file_header`, `cli/rattle:rattle.crate`, `cli/rattle:rattle.shims`, `cli/source-hash:compiler_source`, `cli/sparse:sparse_file`, `cli:cli`, `driver/files:files`, `driver:driver`, `elaborate:elaborate`, `engine:engine`, `interpreter:interpreter`, `known:known`, `lower/order:field_order`, `lower:lower`, `proving/derivation:derivation`, `proving/descriptions:descriptions`, `proving/drafts:drafts`, `proving/goals:goals`, `proving/known-logic:known_logic`, `proving/levels:levels`, `proving/logic-hashes:logic_hashes`, `proving/proof-terms:proof_terms`, `proving/prover:prover`, `proving/quote:quote`, `proving/statements:statements`, `proving/validation:validation`, `resolve:resolve`, `syntax/expand:expansion`, `syntax:syntax`, `traits/held:held`, `traits:traits`, `typeck:typeck`, `types/lang_items:lang_items`.

## Columns of run.tsv

- `how`: `ran` is a check that one of these runs made. `reused` is an answer from Bazel's cache, and `kept` one that the
  machine still had from an earlier step of the same runs.
- `modules in the folder`: the `.antt` files next to the target.
- `axioms allowed`: the axioms that the target's rule lets the checker accept. An empty cell means none.

To make such a record: [proof_run.py](../proof_run.py).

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
  predicted time of a job is the sum of its steps, so an upper bound: in one trial of four small crates in two jobs, the
  longest was predicted at 27 s and took 8 s.

The record above (`run.tsv`) was made before this tool: all of its results are reused, and it is not a fresh run.
