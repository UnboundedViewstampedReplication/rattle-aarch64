# The small AArch64 Linux backend

## OW01. Which process, which file?

Fix compilation limits, a vector of verified crates, the selected main
function and its input dependent claim. Let P be their MIR link with
`linux_calls`. For any static inventory, source and placement hints, form
the list of every piece in index order by evaluating the small generator.
If any piece fails, stop. The file F is the concatenation
`file_of (file_from pieces)`.

[Theorem.pieces_meet_claim](../../rattle/bootstrap/aarch64/proof/src/Theorem.antt)
gives **MeetsClaim usual_config P main claim F** when

1. The source reconstructed with the ordered static IDs denotes exactly P.
2. The MIR verdict supplies `IsVerified` for those crates, limits, main,
   Linux calls, loader and claim.
3. The piece count matches and each generator call returns exactly the
   corresponding bytes. [Cat.are_computed](../../rattle/bootstrap/aarch64/proof/src/Cat.antt)
   derives this from successful comparisons for the whole list.
4. Every function passes `CallOnly plain_call`. The [classifier](../../rattle/bootstrap/aarch64/proof/src/Theorem/Backed.antt)
   accepts runtime forms 0 and 1. Translated calls are out of scope, even
   when a particular test never takes that branch.

The [Arm view](../../rattle/bootstrap/aarch64/mini/compose.py) substitutes
the assembler, runtime, linker and Linux model. The inherited `x86_64`
name in the MIR interface does not select the processor. The
[claim patch](../../rattle/compiler/backend/aarch64/proofs/refinement/linux/specs/Claim.antt.patch)
instantiates the [process predicate](../../rattle/compiler/backend/refinement/linux/specs/Claim.antt)
with `a64Isa`. The file must load for every valid launch and have no
writable code. Given the specified host, start, allocator and possibly
hanging calls, reachable states retain rights, follow the descriptor
table and satisfy the snapshot claim. The claim constrains panic,
traces, permitted operations and the exit postcondition. A single MIR
explanation for an entire run requires fairness and no kill. Termination
additionally requires a totality claim, its return assumptions and
eventual stability of the counted calls.

### Boundaries

* The [small linker](../../rattle/bootstrap/aarch64/backend/src/Linker.antt)
  checks section coverage and placement, text below 2^26 bytes and
  image size plus 32 KiB below 2^31. The compiled configuration, main
  signature and runtime must pass its construction checks. An unsupported
  body can become an overflow stub. Successful verification implies no
  general progress guarantee.
* The process model assumes 4 KiB pages and stronger ordering than Arm
  guarantees. A segment layout proof at a different granule and an
  execution under QEMU do not change this premise. Kernel, instruction
  semantics, native operations, the checker, the representation of MIR
  and the final byte comparison are trust boundaries.
* The [archived cat result](../cat-both.txt) discharges the instance
  obligations for one digest. [F0Final.final](../../rattle/bootstrap/aarch64/proof/src/F0Final.antt)
  is its last implication. No public claim about arbitrary CLI output,
  the optimizing backend, macOS, foreign code or general weak memory
  follows. The [baseline theorem](../../rattle/compiler/backend/aarch64/proofs/cat/README.md)
  separately assumes `IsBuiltFrom` for the supplied bytes.

## OW05. Function refinement obligations

The family below is for the small generator. All paths refer to
[its proof sources](../../rattle/bootstrap/aarch64/proof/src/).
The [shared control modules](../../rattle/bootstrap/proof/src/Control/)
supply the continuations. These are source references to existing
lemmas, not a new kernel run.

| Case | Lemma | Conditions the caller still owes |
| --- | --- | --- |
| Entry | Control/Entering/Start.Planned and Entered, Entering.prologue_runs | Word convention, function lookup, matching declarations, valid plan and placed code. The success continuation needs well formed memory, concrete result and stack room. |
| Values and assignment | Control/Statements.statement_correct, special_runs | Valid local home, operand encodings, Ready and the code span. No success claim for unsupported encodings. |
| Load, store and local storage | Activation/Accesses.after_loading and after_storing, Control/Storage.storage_begins and storage_is_freed | Touched bytes, rights, hidden caller storage, disjoint fresh block and an owned frame. This alone gives no cross thread separation. |
| Branch, switch, block, loop and exit | Control/Running.run_test, Statements.statement_correct and body_correct, Continuing.is_loop and leave | Valid test, placement and jump distances, live exit target and matching continuations. A back edge has no termination proof here. |
| Calls and recursion | Control/Calls.before_call and after_call, Returned.Made | Resolved target, typed arguments, space for outgoing words, matching return address and a continuation indexed by a later state. No acyclicity premise. |
| Return | Control/Returning.return_runs, passes_word and passes_address | No live local blocks, typed result, return code and IsExit continuation. Aggregate and 128 bit results use a place. |
| Labels, abort, unreachable and witness | Control/Statements.statement_correct, Entering.stub_runs | Label does nothing. Abort needs the right trap. Unreachable uses the fault premise. A witness takes the resource path. |

A proof for an arbitrary Linux image would still have to connect the
actual loaded bytes, frame and register convention, all translated service
footprints, kernel interactions and memory ordering to these hypotheses.
The production baseline's [refinement crates](../../rattle/compiler/backend/aarch64/proofs/README.md)
have their own object and host premises. Exchanging a baseline function
for a small generator function requires a new argument.

## OW06. Recursive calls

[Calls.before_call and after_call](../../rattle/bootstrap/aarch64/proof/src/Control/Calls.antt)
hand the callee a new call frame. The continuation must show both more
steps and more instructions on entry. On return it requires a matching
`HasReturned` and restores the caller's result home. These indices and
the saved frame list allow self calls and mutual recursion without a
bound on call depth. They do not prove termination.

The [internal convention](../../rattle/bootstrap/aarch64/backend/src/Statements/Calls.antt)
uses six word registers and a saved pair of 16 bytes. For a finite stack,
start with an empty live interval above SP. Each successful push extends
the interval down by plan size plus 16, leaves older frames disjoint and
decreases the remaining budget by at least 16. Apply the same argument
for each nested call. A matching pop restores SP. If less room remains,
[Entering.prologue_runs](../../rattle/bootstrap/aarch64/proof/src/Control/Entering.antt)
takes the overflow branch before EnterFrame. This assumes a representable
frame, correct code placement and an aligned, valid stack.

[Frame arithmetic and negative control](obligations/frames.py) check
the push, pop, exact fit, signed comparison and caller/callee addresses
for every extra word. Removing the saved pair would read the seventh
argument from 65520 instead of 65536. This is a check of the internal
ABI. It makes no claim for arbitrary foreign calls.

## OW07. Which stops are allowed?

| Path | Evidence and process obligation |
| --- | --- |
| Normal | [Start.main_ends](../../rattle/compiler/backend/aarch64/runtime/theory/lemmas/Start.antt) moves X9 to X0 for syscall 94. [Services](../../rattle/compiler/backend/aarch64/proofs/refinement/linux/specs/Lemmas/Services.antt) observes X0 modulo 256. The exit code and trace must satisfy `claim.ensures`. |
| Panic | An undefined instruction at the permitted trap site denotes `panicked`. `KeepsClaim.may_panic` requires explicit permission. An unrelated fault cannot be explained as that trap. |
| Exhaustion | The designated BRK followed by UDF denotes `overflowed`. The prologue's low stack branch and `stub_runs` can reach the overflow routine. Resource exhaustion gives no success postcondition. A failed Linux allocation returning null is a separate outcome. |
| Kill, hang or fault | Prefix obligations still apply through a kill. Blocking does not imply termination. `KeepsClaim.has_not_crashed` excludes modeled crashes only under the full process premises. |

These are an audit of the existing conditional proof and its statement.
The published per-file summaries in [RESULTS](../../RESULTS.md) retain
their narrower claims. None of these cases establishes liveness for cat.
