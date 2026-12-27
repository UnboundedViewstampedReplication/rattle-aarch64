# Independent arithmetic checks

From this directory use Python 3 and the Z3 Python bindings (tested with
5.5.0). Run `python3 -B layout.py`, `python3 -B launch.py` and
`python3 -B frames.py`. [The log](checked.txt) records the queries. Each
uses fresh solvers. A proof requires satisfiable hypotheses and an
unsatisfiable negation. Unknown, timeout or a missing source anchor fails.

These are unbounded integer and array proofs of explicitly modeled
obligations. They trust the Z3 solver and a manual transcription of the
listed source operations. Source checks detect changes in those expressions.
They are separate from the AnTT process theorem and from real kernel tests.

## OW02. PT_LOAD geometry

[Directory](../../../rattle/bootstrap/aarch64/backend/src/Linker/Directory.antt)
rounds each section to the next 4096 bytes, then text and writable data
to 65536. [Header](../../../rattle/bootstrap/aarch64/backend/src/Linker/Header.antt)
uses identical file and virtual offsets. Assume the load bias is aligned
to the kernel page size and the rounded image fits in 48 bits. For arbitrary
nonnegative section lengths satisfying the small linker size checks,
[layout.py](layout.py) checks file offsets, all three disjoint rounded
mappings, permissions at any address, every byte of an aligned in-text
entry instruction and the writable zero-fill range. A 64 KiB rounded end
can equal 2^31. The last occupied offset remains strictly below it.
The loader model maps the file prefix and zeroes the rest of each segment.
No claim here extends to the kernel implementation or all of execve.

## OW03. Initial stack

[launch.py](launch.py) models the Linux static executable path with a
nonempty argv, possibly empty environment, two sentinel words and packed
NUL terminated strings in ascending address order. Assume a valid
16-byte aligned SP, readable lists, the launch path and stack padding
bounds, and a successful stack reservation. These are the inputs to
[find_top](../../../rattle/compiler/backend/aarch64/runtime/src/launch.rt).
For each list use induction on the pointer count. The current maximum
starts at zero for argv or at the last argument for envp. Each nonzero
item becomes the new maximum. The null advances the cursor by one word.
Likewise each string scan decreases the distance to its terminator.
No UTF-8 assumption enters the bounds.

The six words stored by [record_bounds](../../../rattle/compiler/backend/aarch64/runtime/src/inputs.rt)
then agree with [Environment.bounds_from](../../../rattle/compiler/backend/aarch64/runtime/theory/lemmas/Environment.antt).
The difference of the list pointers recovers argc even if argv contains
empty strings. A stack write below the original SP preserves every input
byte, hence so does any sequence of such writes before main. The runtime
rounds in 4096-byte units even on the 64 KiB guest. The arithmetic result
does not imply that a kernel grants the requested range. Hosted libc
rewriting of arguments is outside the model.
