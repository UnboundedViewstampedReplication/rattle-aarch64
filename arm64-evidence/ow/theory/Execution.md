# OW18. Safety of finite AArch64 Linux executions

There are two checked results. [Execution.finite](Execution.antt) constructs
a labelled path for typed whole-cell samples. [ArmProcess.safe](ArmProcess.antt)
uses the ordered byte run from [OW35](bridge/README.md). In both cases
the Linux process must have the corresponding requests pending and meet
the local memory checks. The conclusion applies to the actual endpoint
of the constructed Linux path, including any finite suffix.

## Nine checks

| Part | What the proof checks | Evidence |
| --- | --- | --- |
| 1 | Construct a replay from a finite typed graph, or project the ordered byte run with its actual thread positions | [Typed](../ordering/fragment/src/Typed.antt), [RunEvents](RunEvents.antt) |
| 2 | Translate the event address through the current address space to an accessible, nonempty physical location. The byte path requires exactly one byte for each CPU memory operation | [Mapped](FiniteProcess.antt), [One](ArmProcess.antt) |
| 3 | Match the event thread to its pending user or kernel request and use its actual continuation | [FiniteProcess](FiniteProcess.md) |
| 4 | Derive CPU answers for loads, stores, both compare outcomes and fences | [UserTurn](UserTurn.antt) |
| 5 | Derive kernel answers for a pinned read, store and wait. Prove the full range length and both projections of the address and byte pairs | [KernelTurn](KernelTurn.antt) |
| 6 | Chain each progress step with the real machine paths between requests, starting at boot | [Execution.path](Execution.antt), [ArmProcess.follow](ArmProcess.antt) |
| 7 | Obtain memory rights for the resulting process from the ordered compiler certificate | [Verdict](Execution.antt) |
| 8 | Prove descriptor history from the starting table. For a joined service also recover the thread model's request and reply with the complete byte list | [CallEvent](CallEvent.antt), [ArmProcess.trace](ArmProcess.antt) |
| 9 | Extend the path through any finite machine suffix. Exclude a crash, restrict panic, require the exit postcondition on exit and exhibit a possible source observation | [Execution.finite](Execution.antt), [ArmProcess.safe](ArmProcess.antt) |

### Two sources of events

The whole-cell path takes one ownership map, a layout, typed samples,
read sources and the graph hypotheses in [FiniteProcess](FiniteProcess.md).
The chosen replay establishes each read condition for the current
prefix. The path includes every progress label and every supplied gap.

The byte path takes the `Prefix` produced by `Joined.emitted` or
`Joined.prefix`. Those constructors require byte-valued initial memory,
a selected or issued trace and `IsAllowed`. Each projected instruction
has a reachable issuing configuration. Reads match the issuing thread's
view, writes fit a byte, and locked operations and fences have a drained
caller queue. A flush changes memory without adding a user event.
This path needs no new assumption of sequential reads from global RAM.

`Projects` permits instructions alone or a single joined read or write.
The event list is newest first. A read projects the received chunk.
A write projects the bytes in the replay's final memory. The Linux
kernel request must carry that exact list, preserving even trailing zeros
that a packed integer alone cannot distinguish. A zero-length transfer
with no kernel store needs a different projection.

### What remains a premise

* Both results consume the compiler's `MeetsClaim` interface, a valid host
  and start, a choice of allocator and the permitted hanging calls.
  [Construct.constructed](Construct.antt) returns this interface.
  The checks do not build a certificate for a new executable.
* The Linux script supplies the pre-states, pending requests and real
  steps between them, including any required address translation, kernel
  work and buffer flushes. Local facts cover visible bytes, allowed loads,
  drained buffers where required, and the computed register and memory
  updates. The byte theorem uses exact reads and excludes arbitrary
  substitutions for bytes the kernel may be changing.
* These premises do not follow from a raw ELF or an arbitrary weak trace.
  The script may include other machine actions in the gaps. The two
  trace conclusions concern the thread service and the closed Linux
  descriptor history, respectively. They do not equate an external
  observation of every weak run with the constructed Linux snapshot.
* Scheduling and allowed replies remain nondeterministic. The results
  need no fairness premise. They give no bound on waiting, termination
  guarantee or unique exit code.

## Evidence and reproduction

| Scoped check | Declarations | Cached dependencies |
| --- | ---: | --- |
| [FiniteProcess](finite-process.txt) | 23 | 341 imports, 7 local groups |
| [UserTurn](user-turn.txt) | 11 | 347 imports, 11 local groups |
| [KernelTurn](kernel-turn.txt) | 18 | 344 imports, 15 local groups |
| [Execution](execution.txt) | 21 | 348 whole imports and one partial, 15 local groups |
| [ArmProcess](arm-process.txt) | 16 | 374 imports, 13 local groups |

All five receipts report zero holes and rejections. Native extensions
were enabled. These are incremental checks. The hashes in the final
receipt include the projected run and call modules and the OW35 inputs.

In the [prepared Linux view](FiniteProcess.md#reproduce-the-scoped-check)
with the absolute checker path exported as `ANTT`, run from `rattle/`.

```sh
bash ../arm64-evidence/ow/theory/execution.sh
bash ../arm64-evidence/ow/theory/arm-process.sh
```

Each script prepares its own small proof project and uses the existing
mounts and normal cache. The second imports the first theorem.
