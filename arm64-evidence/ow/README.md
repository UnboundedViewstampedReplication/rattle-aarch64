# AArch64 Linux verification and experiments

**32 of 37 criteria have evidence at their stated scope.** Two more
have results for an isolated compiler variant. Three have partial evidence.
The [ledger](coverage.tsv) gives each original acceptance criterion,
its dependencies, the reviewed classification and a link into the work.
The count measures distinct tasks. A test, a comparison and a machine
checked implication answer different questions.

[OW17](ordering/separation/README.md) proves ordinary access separation
and wait protection at every live prefix of the verified thread process.
Its additional ARM transfer result needs actual release/acquire observations.
[The combined theorem](ordering/apart/README.md) uses the normal AnTT
cache. It does not certify every weak execution of the emitted ELF.

[OW28](ordering/ordered.md) covers the ownership rule and Quick's direct
scalar integer loads and stores. Eight emitted cases match the expected
44 words. Unaligned accesses remain non-atomic.

## What remains open

* **OW18.** The [Linux pin and snapshot proofs](theory/README.md)
  apply to reachable ordered states and certified finite samples.
  Extending the result to all weak executions needs a connection from
  actual instructions to process steps and observations.
* **OW19.** The [proof command](theory/program.py) checks for overflow
  stubs and refuses a missing or changed result. The [fresh build](program/README.md)
  matched the archived cat ELF starting at the committed linked MIR.
  A new source verdict needs seven library theorems from a full bootstrap.
* **OW26.** [15,000 matched launches per page size](cases/README.md)
  covered 114,387,410 input bytes per kernel. The machines were an
  Apple M2 Max hosting LinuxKit and QEMU TCG running a 64 KiB Linux kernel.
  M5 and DGX Spark measurements are outstanding.
* **OW29 and OW35.** A [typed fragment](ordering/fragment/README.md)
  proves byte separation, ordered instruction shapes and a graph replay.
  The [selector](ordering/owners/README.md) derives private bytes from the sharing invariant. The
  [service proof](services/proof/handoff/README.md) derives transfer
  bounds from MIR and the machine. The [store-buffer proof](theory/README.md)
  covers multithreaded programs with strong byte operations.
  A [separate build](ordering/variant/README.md) tested guards and fences
  in generated code with the unproved linker. Transferring the proofs to
  the production selection of instructions remains open.

## How to read the results

The [small backend theorem](PROCESS.md) assumes the specified 4 KiB
Linux host and ordered memory model. The [arithmetic checks](obligations/README.md)
also cover 64 KiB segment geometry. The [guest runner](guest/boot.sh)
boots a real 64 KiB Linux kernel under emulation. Neither extends the
process theorem to 64 KiB. OW24 measures cold replay of the exact
conditional statements, even while the production obligations remain open.

All 93 service labels have [comparisons](services/README.md).
The production plain-call theorem covers 90 conditionally. For three,
the [adapter](services/proof/adapter/README.md) proves individual
completed exchanges. The checked observer mismatch remains visible.
The [instruction experiments](cases/README.md) separate public vectors,
test-only model extensions and the 16 QEMU discrepancies from another
corpus. The [herd7 runs](ordering/LITMUS.md) enumerate allowed outcomes.
The [thread experiments](ordering/THREADS.md) exercise generated runtime
code on both kernels.

## Check the records

From the repository root with Python 3, run

```sh
python3 -IB arm64-evidence/ow/status.py
```

This checks local receipts, proof module hashes, controls and ledger
structure. It reports the reviewed classifications. It does not rerun
Linux, the solver, the full bootstrap or the proof kernel. The individual
evidence directories give those commands and dependencies. Use
`status.py --table` to regenerate the table below.

An `audit` or `inventory` answers a mapping or review request. A
`solver` result is a symbolic check against a specified model. An
`antt` entry has checked declarations with the hypotheses stated in
its evidence. A `test` records observations. Both `fragment` and
`partial` are excluded from the covered count.

| ID | Result | Evidence | Scope |
| --- | --- | --- | --- |
| OW01 | audit | [State the small backend theorem precisely](PROCESS.md) | Quantified theorem and boundary of the small generator. |
| OW02 | solver | [Prove the 64 KiB Linux loader layout](obligations/layout.py) | Two granules. PT_LOAD geometry, rights and entry, conditional on the specified loader. |
| OW03 | solver | [Prove initial stack and environment layout](obligations/launch.py) | Packed Linux arguments, environment and stack under successful reservation. |
| OW04 | antt | [Connect statics and tables to MIR](theory/README.md) | General small-backend statics and table evaluation, with no populated dynamic table cache. |
| OW05 | audit | [Compare function refinement premises](PROCESS.md) | Function cases, placement, continuations and outstanding hypotheses. |
| OW06 | audit | [Compose calls and recursive frames](obligations/frames.py) | Internal call ABI, recursion invariant, exhaustion and a wrong seventh argument. |
| OW07 | audit | [Prove panic, overflow and process exit behavior](PROCESS.md) | Normal exit, resource stops, panic and interrupted executions in the process predicate. |
| OW08 | solver | [Prove page allocation and ownership](obligations/pages.py) | Anonymous private maps, discard, release, leaks and reuse under exclusive ownership. |
| OW09 | inventory | [Map the 93 Linux service cases](services/coverage.tsv) | All 93 mapped. Three translated cases fall outside IsPlain. |
| OW10 | antt | [Close file and descriptor service proofs](services/proof/adapter/README.md) | File group including openat success, errno, flags and fresh descriptor. Local adapter required. |
| OW11 | antt | [Close vectored I/O service proofs](services/proof/README.md) | Eight message and vector operations. Partial prefix bounds and table protection. |
| OW12 | antt | [Close socket operation proofs](services/proof/README.md) | 38 socket cases including 25 options under the model's buffer conditions. |
| OW13 | antt | [Close waiting, clocks and control service proofs](services/proof/adapter/README.md) | 26 controls. Local adapters for pipe2 and fcntl_getfl on success and failure. |
| OW14 | antt | [Derive executable construction from compiled MIR](theory/Construct.antt) | Computes pieces from MIR. Changing executable text rights from 5 to 7 fails. |
| OW15 | antt | [Compose the ordered-memory process theorem](theory/README.md) | Ordered theorem for the supported plain-call fragment on 4 KiB TSO. |
| OW16 | antt | [Prove the ARM atomic instruction cases](ordering/atomic/check.txt) | Single-instruction semantics including both CAS outcomes and alignment faults. |
| OW17 | antt | [Prove absence of conflicting ordinary accesses](ordering/separation/README.md) | Verified process prefixes, ordinary actions and waits. ARM transfer order for observed release/acquire chains. |
| OW18 | partial | [Prove finite execution safety under ARM ordering](theory/Samples.antt) | Finite safety for certified samples. The step relation and observation map remain caller obligations. |
| OW19 | partial | [Connect proof replay to source programs](program/README.md) | Fresh ELF from committed linked MIR. Seven missing library theorems prevent a fresh source verdict. |
| OW20 | test | [Check environment and startup edge cases](cases/README.md) | Raw argv, env, initial registers, auxiliary vector and SP at both page sizes. |
| OW21 | test | [Run the instruction model against a processor](cases/results/public.txt) | Public 6458-case generator at recorded seed. 82 observations use isolated model extensions. |
| OW22 | test | [Compare file, socket and descriptor programs](services/README.md) | Generated Rattle service routines compared with native C on both page sizes. |
| OW23 | test | [Exercise memory-order and thread workloads](ordering/THREADS.md) | Synchronization and contention, repeated rounds and forbidden outcomes. |
| OW24 | antt | [Recheck the assembled theory without caches](theory/checked.txt) | Empty-cache replay of the ordered and conditional finite theorems, including two rejected controls. |
| OW25 | test | [Compare Linux service requests against C](services/README.md) | 502 requests per mode per kernel, all service labels exercised. |
| OW26 | partial | [Stress dynamic stack and register setup](cases/README.md) | 15,000 matched launches per page size on M2 Max and QEMU TCG. Missing M5 and DGX Spark. |
| OW27 | test | [Exercise float and unaligned memory semantics](cases/results/edges.txt) | Float, unaligned and fourteen-argument program on hardware and emulation. |
| OW28 | antt | [Prove ordered accesses for shared state](ordering/ordered.md) | Frame ownership and scalar ordering. Quick emits guarded integer transfers. Baseline and O3 unchanged. |
| OW29 | fragment | [Prove kernel handoff and compare exchange ordering](services/proof/runtime/README.md) | Checked guarded CAS behavior. Production syscall wrappers lack both barriers. Fenced generation is isolated. |
| OW30 | test | [Compare weak-memory litmus outcomes](ordering/herd.txt) | herd7 7.59, 15 allowed and 17 forbidden outcomes. |
| OW31 | test | [Exercise oversubscribed wait and wake paths](ordering/THREADS.md) | Forty workers with bounded timeouts and deliberate missing wakes. |
| OW32 | test | [Exercise refused thread creation and reclamation](ordering/THREADS.md) | Refused starts and memory reuse after reclamation at a 64 MiB limit. |
| OW33 | test | [Compare large batches of real program inputs](cases/results/compare.txt) | Independent equivalent program, 900 vectors and 16 argument and panic cases. |
| OW34 | antt | [Relate observations to finite ARM executions](ordering/fragment/README.md) | Finite reads-from and ordering constraints exclude stale message passing. |
| OW35 | fragment | [Connect allowed ARM executions to the ordered model](theory/README.md) | Strong byte programs under IsAllowed. Typed whole-cell services need additional hypotheses. |
| OW36 | antt | [Connect entry code to a running verified main](theory/README.md) | Startup and first call under the existing loader and resource assumptions. |
| OW37 | antt | [Transfer each process observation to MIR](theory/Events.antt) | Every reachable ordered prefix. Reply from idle rejected. |
