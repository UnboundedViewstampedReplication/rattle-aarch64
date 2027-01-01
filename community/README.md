# Rattle ARM64 community

We compare what compilers emit, what processors do and what formal models
predict. Projects can share tests and publish comparable results while
keeping their own implementations, release schedules and maintainers.

[Report a result](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml) · [Propose a collaboration](https://github.com/parasxos/rattle-arm64/issues/new?template=proposal.yml) · [Contributing and leadership](../CONTRIBUTING.md)

[Compare results in your browser](https://parasxos.github.io/rattle-arm64/compare.html) · [Change a saved return address](https://parasxos.github.io/rattle-arm64/return.html)

[Compare hardware runs](https://parasxos.github.io/rattle-arm64/compare.html#hardware) · [Try two calls](branch-link/README.md) · [Check a Pi or Graviton2](https://github.com/parasxos/rattle-arm64/issues/84)

## Use Rattle in another project

[Try Mimesis on a Mac](mimesis/README.md) · [Reuse a Linux compiler](reuse/README.md) · [Run Maraca’s overflow test on a Mac](maraca/README.md) · [Call Rattle from Python](fibonacci/README.md)

[Try a checked Rattle by Example lesson](by-example/README.md) · [Check Mac page sizes](page-size/README.md) · [Generate Open Rattle inputs](open-inputs/README.md)

[Run a file from IntelliJ IDEA](idea/README.md) · [Disassemble two Rattle functions](explorer/README.md) · [Test two UVR revisions](reuse/README.md#try-two-uvr-revisions)

[Compare Foundation outputs](foundation/README.md) · [Run two memory ordering tests](flags/README.md#can-both-threads-read-zero) · [Reproduce a stalled Mac socket read in C](../macos/repeat/README.md#what-it-found)

## Pick a question

| Question | What we observed | What another implementation could add |
| --- | --- | --- |
| [Can Python call a Rattle library?](fibonacci/README.md) | Simon Massey’s Fibonacci example matched Python on all 48 inputs that fit in a 32-bit result. | Run the same tests against your own library through the C ABI. |
| [How far can one frame store reach?](stack/README.md) | A store at −256 bytes fit in one instruction. At −264 we used two. | Show the instructions your compiler emits for each slot and which ones its proof covers. |
| [What happens when the two inputs to max are equal?](maximum/README.md) | Two branch conditions give the same result and take different paths on a tie. | Trace the choice in a linked Mac executable and identify the claim that covers it. |
| [Which chips support CFINV and RMIF?](flags/README.md) | Clang accepts LSE on Neoverse N1 but rejects these two instructions. | Compare the compiler target with the features reported by Linux. |
| [How many steps does one swap take?](#one-swap-three-moves) | The ARM64 proof uses three moves for one virtual register swap. | Show where your model requires exactly one step. |
| [Do the same 35 cases agree on another CPU?](#first-experiment) | We have recorded inputs and outputs for each case. | Run them on a new processor or predict the outputs with another model. |

One case is enough to start. [Share the result](https://github.com/parasxos/rattle-arm64/issues/new?template=result.yml)
with a link to the code where you maintain it.

## First experiment

Do different processors and models agree on **35 AArch64 cases**?
There are 22 integer cases, 5 control flow cases and 8 memory cases.
For each one, compare the state after one instruction against the same
archived observation. A single disagreement is worth reporting.

| Existing evidence | What it checks |
| --- | --- |
| [Linux ARM64 recording](https://github.com/parasxos/rattle-arm64/actions/runs/51326237169) | Two runs of the instructions against the archived outputs |
| [Original 35 rows in Open Rattle](https://github.com/openrattleorg/rattle/blob/82c072b70c3a7b26b077e7c1910bddd1f765c112/arm64-model/test/hardware/cases.tsv) | The same data shared across projects |
| [Lean and AnTT replay](https://github.com/openrattleorg/rattle/blob/main/arm64-model/test/hardware/README.md#replay-the-original-35-cases-in-lean-and-antt) | Two models checked against those observations |

These examples cover only the recorded inputs and observed state. Agreement
on all 35 does not prove that the models are equivalent or a compiler is correct.

[Five tagged addresses](tagged/README.md) extend the 35 cases to 40.
Compare a model against the complete recording or read just the five
predictions. The original 35 case commands below still use the same data.

## Where the recorder runs

The [Rattle Foundation](https://github.com/rattle-foundation/rattle/commit/9895cced5831a5d578891074f7c368b0c581acfe)
replays the 35 observations in Lean and records the instructions twice on ARM64.
See the runs on [12299f5](https://github.com/rattle-foundation/rattle/actions/runs/53084482055/job/164381573995)
and [0c2692a](https://github.com/rattle-foundation/rattle/actions/runs/53123567690/job/164504078640).

[Open Rattle](https://github.com/openrattleorg/rattle/blob/be65e8e9232bd0efb6a241f8e7074f545eaea30f/arm64-model/test/hardware/README.md#source-and-scope)
also uses the recorder with fresh inputs from its Python generator.
On [1a37b1d](https://github.com/openrattleorg/rattle/actions/runs/52980797009/job/164039507881)
and [218cbf8](https://github.com/openrattleorg/rattle/actions/runs/53038485870/job/164231878482)
it compared the Lean model with the processor across 162 instruction forms.
The [Rattle implementation of the input generator](open-inputs/README.md)
is a separate experiment. Neither project needed our compiler for these runs.

## Try it

From the [repository](https://github.com/parasxos/rattle-arm64) root with
Python 3.7 or newer, on any architecture, run

```sh
python3 community/compare.py --export > reference.tsv
python3 community/compare.py reference.tsv
```

Expect `35/35 recordings match`. This round trip checks the format only.
To see a failure, change `bc04000000000000` to `bc05000000000000` in the
first row's `out` field and repeat the second command. The first difference
should be `integer-00000`, field `out`.

## Record on Linux ARM64

Use an AArch64 Linux checkout with Git, Bash, Python 3, GNU coreutils,
binutils, native GCC at `/usr/bin/gcc` and the static C library. Choose
a new directory for the evidence.

```sh
bash community/record-linux.sh ./my-run
(cd my-run && sha256sum -c SHA256SUMS)
```

The [recorder script](record-linux.sh) checks the source, reference and
input hashes against the [pinned workflow](../.github/workflows/github-hardware.yml)
before running the instructions. It compares both recordings to the reference
and to each other. Share all six files in the manifest and the manifest itself so another
person can check every digest. Review the machine details in `device.txt`
and remove private paths from any terminal output you post. Editing a
recorded file invalidates its checksum. To package the original files
with GNU tar, run

```sh
tar --owner=0 --group=0 --numeric-owner -czf my-run.tar.gz -C my-run \
  device.txt record.c cases.tsv input.cases first.tsv second.tsv SHA256SUMS
```

Include the command output. State whether the machine was physical,
virtualized or emulated. Credit each contributor by their preferred
public name and link the work they did.

## Compare another model

Export the reference as above. Give your implementation only the first
seven fields. Append its three predicted fields for every case, then run
the comparator on that file.

```sh
cut -f1-7 reference.tsv > input.cases
# Run your implementation on input.cases to produce predictions.tsv.
python3 community/compare.py predictions.tsv
```

The [selection](../arm64-evidence/replay35.py) takes the first ten fields
of each [sample row](../rattle/compiler/backend/aarch64/model/tests/vectors/README.md#what-a-vector-is).
Use tabs, no header or comments, and omit the sample's final note.

| Fields | Contents |
| --- | --- |
| 1 to 5 | `id`, `class`, `inst`, `asm`, `word` |
| 6 and 7 | Initial registers and memory, `in` and `memin` |
| 8 to 10 | Final registers, memory and termination, `out`, `memout`, `end` |

Rows can arrive in any order. Each ID must occur exactly once. Field
contents must match byte for byte, including the input fields. The comparator
is strict: it exits nonzero unless all 35 IDs are present. If your model
omits a case, keep the partial predictions, list the skipped IDs in the
result report and include the comparator's rejection as evidence. Do not
fill a skipped output with the archived answer. The comparator stops at the
first discrepancy, so its partial count gives only the rows checked so far.

## Apple Silicon

[Compare the M2 Max and cmdaniel's M4 Max](m4-max/README.md) with Python.
After recording your own run below, compare it with
`python3 -B community/m4-max/replay.py "$out"`.

The [Mac experiment](../arm64-evidence/wc/oracle/README.md) has its own
inputs. It checks 26 encodings and 34 executions. On an Apple Silicon Mac
with macOS 26 or newer, Python 3 and the Xcode command line tools, use the archived compiler
output to record fresh states.

```sh
out=$(mktemp -d)
cp arm64-evidence/wc/records/encoded.txt "$out/"
python3 -IB arm64-evidence/wc/oracle/hardware.py "$out/encoded.txt" "$out"
echo "$out"
```

Share the chip model, macOS version and the new `before.txt` and `after.txt`.
Addresses can change between runs. Follow the [model replay instructions](../arm64-evidence/wc/oracle/README.md#replay)
using your own input states to compare results. Report hardware and model
checks separately. The Linux comparator expects a different format.

## One swap, three moves

Start with 7 in register `a` and 9 in `b`. The virtual instruction
`Exchange a b` swaps them. When does the swap finish?

| ARM64 step | a | b | Scratch register X16 |
| --- | ---: | ---: | ---: |
| Start | 7 | 9 | unused |
| Copy a to X16 | 7 | 9 | 7 |
| Copy b to a | 9 | 9 | 7 |
| Copy X16 to b | 9 | 7 | 7 |

After the second move, both registers hold 9. The original 7 is still in X16.
[Follow the three moves](../rattle/compiler/backend/aarch64/virtual/theory/src/QuickForms.antt#L482-L500)
in `exchange_runs`. The [ordinary rule](../rattle/compiler/backend/aarch64/virtual/specs/Follows.antt#L165-L201)
requires at least one native step. The final state must represent the virtual result.

This example only swaps registers. For an instruction that qualifies for
[the atomic rule](../rattle/compiler/backend/aarch64/virtual/specs/Follows.antt#L203-L251),
exactly one step makes the specified memory access. The steps on either side
have no data access rights. The model lets another thread change memory before
or after that access.

The table is a worked example. The links point to the proof source.
