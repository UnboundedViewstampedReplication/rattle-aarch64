# OW18 finite process safety for a linked replay

[FiniteProcess.safe](FiniteProcess.antt) constructs a reachable Linux
process for the order chosen by [Typed.run](../ordering/fragment/src/Typed.antt).
For that endpoint it proves memory rights, a descriptor trace valid from
the initial open table, the launch claim, and a possible source
observation. The claim excludes a crash, restricts panic and calls,
requires the trace invariant, and requires the exit postcondition if
the observed status is an exit. The proof imposes no scheduler fairness
or termination premise and proves no liveness result.

[Execution](Execution.md) adds concrete answers and arbitrary finite
trailing steps to this result. It also describes the distinct byte
execution theorem.

## Inputs

* The ordered compiler certificate has type `MeetsClaim` for the given
  runtime defaults, program, main, claim and file. This is the interface
  returned by [Construct.constructed](Construct.antt). The appendix
  applies its `runs` field at a host and launch satisfying `IsHost`,
  a boot process satisfying `IsStart`, the chosen hanging calls and an
  arbitrary allocator. It does not import Construct or build the
  certificate for a particular program.
* `Typed` checks the instruction samples against one ownership map.
  `Layout` requires fitting operands and a consistent whole-cell
  partition. The projected events must be unique. The graph needs a
  uniform path bound, read sources with the required coherence and
  from-read edges, complete per-thread positions and local order edges.
  The proof computes the replay. It returns a sorted permutation,
  preservation of per-thread order, sequential observations, sample
  explanations, nonconflict and the overlap result.
* `Script` supplies one pre-state and pending request for each event
  of that chosen replay. `Linked` supplies actual finite closed-machine
  steps from the preceding endpoint to the pre-state, and a valid
  request answer conditional on the read matching the replay. For a
  nonreading event the answer is unconditional. The first gap begins
  at boot. An empty script ends at boot.

## What connects the two machines

A user turn requires the named thread to be running with the given
request. The CPU cases match a load, a plain store, a locked read and
modify request, an unchanged locked request, or a drain. For a memory
case, a nonempty accessible buffer in the current thread view must
match the access kind, virtual start and physical location. The CPU
tags `acquire` and `release` describe projected actions. A matching
request alone does not establish an instruction's ordering strength.

A kernel turn requires a pending in-kernel request on the same thread
and a clear fence condition. The cases cover a 32-bit load, a pinned
read, and a store. Buffer values are packed little endian. Answers
come from `Machine.Step.UserAnswer` or `Machine.Step.KernelAnswer`.
The proof constructs each progress step and updates the thread
continuation, including the pin update on a kernel step.

`follow` discharges each read condition using sequentiality and chains
the steps from boot. The final state is computed from the script. Its
snapshot supplies the observation. Compared with [Samples.process](Samples.antt),
this route removes the arbitrary prefix relation, the advance rule
for all prefixes, the proposed final snapshot, and a separate
`RunsWell` premise.

A full transfer from a weak execution still needs evidence for these
inputs, especially the pending requests, intervening steps and
conditional answers along the computed permutation. The theorem does
not establish that every weak execution has such a script, that its
external observation equals the constructed snapshot, or that its
initial memory and operand widths are faithfully projected. Gaps may
contain additional real machine steps. The conclusion concerns the
computed endpoint, with no trailing steps after its last answer.

## Reproduce the scoped check

Use a disposable Linux source tree containing the repository's `rattle`,
`antt`, `x86-model` and `arm64-evidence/ow` directories. Prepare the
same AArch64 view as [samples-check.sh](samples-check.sh). If it is
already present, run only the final command inside its `rattle/`.

```sh
cd rattle
bash bootstrap/mounts/generate.sh
python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model
bash ../arm64-evidence/ow/theory/view.sh
ANTT=/path/to/antt bash ../arm64-evidence/ow/theory/finite-process.sh
```

The runner uses a private RattleMiniProof project with absolute mounts
from that view, including the AArch64 Linux chip, Linux descriptors
and A64. It imports the ordering modules through the same renamings
as `finite.sh`, `graph.sh` and `samples.sh`. With
`--prepare NEW_DIRECTORY` it only prepares the project under
`NEW_DIRECTORY/bootstrap/proof` for another module to import.

The [archived receipt](finite-process.txt) records 23 declarations,
zero rejections and zero holes. It trusted all 341 imported modules
and 7 of the 23 local declaration groups from the cache. Native
extensions for naturals, characters and strings were enabled. The
retained checked file and its overlay sources were compared with the
current sources before appending their hashes to the receipt. The
original check ran in the private project with the checker arguments
shown in the runner. No new proof run was made to package this result.
