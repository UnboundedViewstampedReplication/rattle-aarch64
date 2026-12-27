# A bounded service handoff (OW29)

[The two handoff lemmas](src/Lib.antt) instantiate
[the Linux file footprints](../src/Files.antt) and the ordered fragment's
[fenced service and byte loan](../../../ordering/fragment/src/Bridge.antt).
They derive the bound on a successful return. They require a positive
capacity and a private buffer owned by the calling thread.

* For a read, MIR permission implies the count fits the received bytes.
  Completing [fill_buffers](../../../../../rattle/logic/semantics/machine/src/World.antt)
  implies those bytes fit the requested capacity. In the fragment's byte
  model the received prefix is delivered and all other bytes are unchanged.
  The received prefix can exceed the returned count.
* For a write, MIR permission bounds the count by the bytes sent.
  Induction on the machine's `sent_numbers` proves that this list has
  exactly the requested length.

The loan covers the entire capacity during either call and ownership
returns pointwise. The statements concern a single successful exchange
in the [ordered fragment](../../../ordering/fragment/README.md).
They leave the correspondence between fragment byte arrays and machine
memory, and the ordering behavior of production code, outside the proof.

To reproduce the [receipt](checked.txt) from a disposable Linux checkout
with the repository's AnTT binary on PATH, run

```sh
(cd rattle && MOUNTS_EXTRA=modules-proofs MOUNTS_OUT=build/mounts-proofs bash bootstrap/mounts/generate.sh)
cd arm64-evidence/ow/services/proof/handoff
antt check --no-cache -j 4 src
```
