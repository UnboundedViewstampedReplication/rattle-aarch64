# OW29. A single-buffer transfer in the production thread model

[Service.antt](Service.antt) constructs a finite sequence of
[thread process steps](../../../../rattle/compiler/backend/aarch64/proofs/refinement/threads/src/Machine.antt)
for one successful read or write. The caller can start with pending
stores. The proof uses the caller's initial buffered view, `seen_by`,
as the reference for all bytes.

## Results

* `read` and `write` start with the user's registers ready. Entry
  resolves the transfer against the buffered view. The kernel gathers
  bytes, sends the request and accepts the reply. The outgoing request
  of a write includes exactly the requested number of bytes from that
  view. The proofs derive the return-count bounds from the Linux row.
* `read` constructs a store for the received prefix and proves the
  store is permitted by the kernel write footprint. A short or empty
  chunk is allowed. The return count can be smaller than the chunk
  length. `write` adds no kernel store.
* `drain` constructs a landing step for each store in the caller's
  queue in FIFO order. Before the kernel acknowledges completion,
  the caller's queue is empty and RAM agrees with the required result
  at every address. Other threads do not need to drain.
* `read_buffer` and `write_buffer` identify the exact pin in the last
  copying state. It covers the whole capacity, including any unused
  suffix. Only a read marks it as being filled. The next step,
  `has_copied`, removes the caller's pin without changing memory.
  The final RAM of a read matches the [fragment's received function](../../ordering/fragment/src/Regions.antt)
  at every address. A write preserves the caller's initial view.
* `path` joins the steps from entry through the answered state. The
  [Handoff](Service.antt) record identifies both endpoint states,
  the appended request and reply, and the final memory. `resume`
  extends this path to ready registers when the host supplies its
  register return relation.

## Assumptions and limits

The initial process is live, with the caller ready at a host service
that uses `finds_transfer`. The resolver must return the specified
single range when evaluated on that caller's view. The host must use
the Linux row for this name and the row must allow this nonnegative
reply on the trace including the newly appended request. Capacity
is below 2^63. A read additionally requires bytes below 256 and a
chunk no longer than capacity.

This is an existence proof for a schedule without interfering steps.
It starts at the host's service classification. It does not derive
that classification from a particular executable, prove the initial
process reachable, or model all schedules. It makes no claim about
hardware barriers, compare-exchange dependencies, the closed Linux
machine, failures, retries or termination. An empty chunk at a valid
buffer is covered. No claim is made that the resolver accepts a
zero-capacity buffer.

## Check

The [development receipt](service.txt) records 35 admitted declarations,
zero rejections and zero holes. The checker trusted 174 imported modules
and 26 of 35 local declaration groups from cache. Native extensions
were enabled. This is a scoped development result.

Use the [Linux prerequisites](../README.md#reproduce) with `ANTT`
exported as an absolute executable path. From the repository root,
prepare a disposable view and check only this module.

```sh
set -eu
work=$(mktemp -d)
git archive HEAD rattle antt/lib antt/port antt/third_party x86-model \
    arm64-evidence/ow/theory arm64-evidence/ow/ordering/atomic/src \
    arm64-evidence/ow/ordering/fragment/src | tar -xf - -C "$work"
(
    cd "$work/rattle"
    export LC_ALL=C
    theory=../arm64-evidence/ow/theory
    bash bootstrap/mounts/generate.sh
    python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model
    bash "$theory/view.sh"
    bash "$theory/bridge/service.sh"
)
```

[service.sh](service.sh) mounts the existing atomic and region modules
under the proof library's namespace. The source copy stays in `$work`
for inspection. Cache hit counts can vary.
