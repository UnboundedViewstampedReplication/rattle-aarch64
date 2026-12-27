# Scalar fallback for unknown alignment

[The proof](src/Lib.antt) uses the native A64 step function on
`DMB ISH`, an ordinary scalar `Load` or `Store`, then `DMB ISH`.
It works for every width, register, base, offset and state, without
assuming natural alignment of the effective address.

* `refines` compares the whole sequence with the original instruction.
  On success the final state is identical except for another eight bytes
  of PC advancement modulo 2^64. On a fault the same fault is reported
  and the final DMB remains in the unexecuted suffix. This includes the
  ISA's stack pointer alignment check. Page access belongs to a higher layer.
* `marks` proves that both DMBs are fence accesses. The middle instruction
  has the same memory access as before, still marked weak by `Apart`.
* `ordered` uses the Arm `Suffices` rules for each byte represented in
  an execution. Given the two fence events and the weak event in program
  order, it derives `Before` from earlier effects to this byte and from
  this byte to later effects, and across the entire sequence.

These are local sequence and ordering results. They do not prove that the
emitter inserts the sequence, that a multi-byte unaligned access is atomic,
or that a selector requiring a strong mark can accept the middle instruction.

## Reproduce

Use the [AArch64 proof view](../../theory/view.sh). Set `APART_MOUNTS` to
its generated `rattle/build/mounts` and `ANTT` to the checker, then run
`python3 -B check.py` here. The temporary view redirects the generated
model import prefix in `Apart` to the source `A64` modules so that both
predicates and execution use one ISA. [The recorded check](check.txt)
used the normal cache.

## Selecting the path

[Guard](src/Guard.antt) checks the three LSL shifts and CBNZ dispatch
against the A64 model. For a general address register other than X16,
the branch takes the slow path exactly when the effective address is
misaligned. The PC reaches the aligned transfer at +8 or the first
barrier at +16. The branch after the aligned transfer skips to +28.
The proof also checks the aligned transfer's result, direct byte
accesses and preservation of registers other than the X16 scratch.
A bare SP takes the aligned path under the ABI's stack requirement.

Run the same checker with `--guard` for the
[separate guard check](guard.txt). The lowering normalizes nonzero
offsets and indexed operands before the test. The step lemmas start
at the resulting zero-offset transfer.
