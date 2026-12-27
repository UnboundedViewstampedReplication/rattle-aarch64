# Stack ownership from the production sharing invariant

[Lib.antt](src/Lib.antt) constructs one byte map for all threads in a
`Shared build whole` state. It reads `shared.ghost.chart.owner`, consults
the recorded region and checks `is_private` against the common memory.
A region label by itself includes other storage such as thread locals.
A frame label requires membership in the stack and absence from **every**
MIR block. Other bytes receive the conservative ordered classification
`public_word`. This classification grants no permission to access them.
Mapping, lifetime, access rights and kernel exclusion remain separate
obligations.

* `local_private` takes the production local private test for a present
  thread and derives a frame label using `really_private` and `stack_owner`.
* `plain_stack` goes from the selector result to the thread model. If the
  selector chooses plain, each byte in the machine access lies on the
  accessing thread's actual stack, has its region label in the common chart,
  and satisfies the production `IsPrivate` predicate.
* These are pointwise results for a shared state and a supplied machine
  access. They do not construct the ghost invariant from a binary or carry
  the map across state transitions. The release compiler does not consult
  this selector.

With the repository's AnTT and AArch64 assembler proof mount in place,
run from the repository root in an isolated Linux checkout.

```sh
cd arm64-evidence/ow/ordering/owners
antt --version
antt check -j 2 src/Lib.antt
```

The [scoped check](check.txt) admitted ten declarations with zero holes.
It trusted 170 of 185 imported modules from the regular cache. For this
run the generated AArch64 assembler mount was copied from the existing
mounts directory to the isolated mounts-proofs path. The checker reported
two notes or warnings in imported modules.

## Deriving local write authority

The [additional check](gate.txt) accepted 18 declarations, including
the ten above. The new `weak_at` test requires a present local and a
successful home selection. For every byte of this operation, `private_at`
recovers local privacy from the global memory view. Then `exclusive_at`
gives the local write authority used by [StaysApart](../apart/README.md).
Missing locals and nonprivate bytes cannot pass. This fallback does not
grant a mapping or access right.
