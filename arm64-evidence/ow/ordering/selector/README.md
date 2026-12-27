# Byte ownership selector for OW28

This separate AnTT project imports [OrderedFragment](../fragment).
For a scalar read or write with no displacement, `select` takes the byte
ownership map, thread, width, base register and machine state. It computes
the effective address and validates the stack rule, natural alignment and
64-bit range. It accepts a plain access only when every byte belongs to the
thread's frame. When every byte is public it selects acquire or release.
Otherwise it refuses the access, including outstanding loans and mixed owners.

The ownership map is an input for the current epoch. The project does not
infer escape information from a source program, track ownership changes
across epochs, or modify the production compiler. It uses the instruction
model's register and state conventions and assumes the caller supplies
encodable operands. The proof covers scalar loads and stores.

To reproduce from the repository root with the repository's AnTT on PATH,
run these commands in a disposable Linux checkout.

```sh
(cd rattle && MOUNTS_EXTRA=modules-proofs MOUNTS_OUT=build/mounts-proofs bash bootstrap/mounts/generate.sh)
cd arm64-evidence/ow/ordering/selector
antt --version
antt check --no-cache -j 3 src
```

[Fresh check](check.txt) admitted 35 declarations with zero holes.
`coverage` proves by induction that every byte in the half-open interval
belongs to the selected domain. `sound` derives `Schedule.Allowed` for both
transfers. `selected` shows that each successful `emit` returns the fragment's
instruction and satisfies that contract. `no_plain` excludes even a single
public byte from a plain access. `ordered` checks the resulting acquire and
release events in the imported A64 model. `mixed_refused` and
`unaligned_refused` establish refusal for arbitrary states and widths.

The concrete reductions in [Lib.antt](src/Lib.antt) include a frame whose
last byte at address 71 is public. At address 64 an eight-byte access fails,
a four-byte access stays plain, and a one-byte access at 71 uses acquire
or release. Other cases cover loaned and foreign frames, an invalid stack
pointer, misalignment at 65, and the final aligned word of the address space.
