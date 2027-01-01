# The same 34 steps on an M2 Max and an M4 Max

[cmdaniel’s M4 Max recording](https://github.com/parasxos/rattle-arm64/issues/83#issuecomment-8215042702)
on macOS 27.3.1 matched the [M2 Max reference](../../arm64-evidence/wc/records/oracle.txt)
on macOS 27.3 across 26 instruction words and 34 executions.
All 442 output fields agreed after accounting for the two address changes.
The [inputs](before.txt) and [outputs](after.txt) come from the unmodified
[runner at 7479f90830](https://github.com/parasxos/rattle-arm64/tree/7479f90830e2bb2725afd4df6faf314c057f84f2/arm64-evidence/wc/oracle).

## Compare the recordings

From the repository root, run this on any machine with Python 3.

```sh
python3 -B community/m4-max/replay.py
```

The script verifies both submitted SHA-256 digests. The first input puts
code 5,095,424 bytes higher and data 5,092,800 bytes lower. Those two
shifts apply to every row. PC, X5, X30 and the ADRP result in X0 move with
code. X4 moves with data. Every other field must match exactly.

To compare [your own recording](../README.md#apple-silicon), pass its output
directory as the argument. Only the bundled files have published digests.
A different memory layout can cause a mismatch. The comparison covers the
recorded states only.

## What if the return skips one instruction?

In row 23, `BL` (`0x94000003`) jumps to `PC+12` and saves `PC+4` in X30
on both chips. [Move the return address in the diagram](https://parasxos.github.io/rattle-arm64/return.html)
or run the same experiment here.

```sh
python3 -B community/m4-max/control.py
```

The script checks the original recordings, then changes only X30 to
`PC+8` in a temporary copy of [M4 Max output row 23](after.txt#L23).
It passes only if [replay.py](replay.py) rejects that exact change.

```text
PASS rejected changed copy, after row 23 bl x30 expected 4335903664, got 4335903668
```

## Can an independent model predict both recordings?

[Peter Marreck's Python model](https://github.com/parasxos/rattle-arm64/issues/83#issuecomment-8252522954)
reproduced both output files byte for byte from the instruction words
and starting states. This was an offline comparison.

Peter pointed out the overflow in row 30. What happens when the
subtraction also needs a borrow? [Try a new input on the M2 Max](subs/).
This extra case is separate from the two original recordings.

## Model checks

[Lean 4.33.1](lean.txt) computed the successor states directly from the
M4 Max inputs. All 442 fields matched the submitted outputs without
adjusting any addresses.

[AnTT checked 34 equalities](antt.txt) using these exact M4 Max inputs and
outputs with native extensions enabled. The checker reported no rejected
declarations, holes or cache hits. See the [replay instructions](../../arm64-evidence/wc/oracle/README.md#replay).
The receipt omits local directory prefixes. Each equality covers one
recorded execution with 13 observed fields.

To check the M4 inputs directly against the [Lean model](../../arm64-evidence/wc/oracle/Model.lean),
use a scratch directory with Lean 4.33.1. The Python comparison above
does not run Lean or check a proof.

```sh
out=$(mktemp -d)
cp community/m4-max/before.txt community/m4-max/after.txt arm64-evidence/wc/records/encoded.txt "$out/"
lean --run arm64-evidence/wc/oracle/Model.lean "$out/before.txt" > "$out/lean.txt"
python3 -B arm64-evidence/wc/oracle/compare.py "$out"
```
