# The checker's core fixtures under both kernels

**antt-core's two kernels, the new one and the proved one, accept and refuse the same files of
`antt/fixtures/accept` and `reject` that reach a kernel, on ARM64 Linux.**

```
python3 fixtures.py ANTT_CORE ../../../antt/fixtures -o results.tsv
```

`ANTT_CORE` is an `antt-core` built from this source. The one measured has sha256
`3c51d66de32736aa30b05633c2ef1d619f2822a1cf2e80ef8eb9203e2da7181a` and BuildID
`9e1ae6f99ae246a4f506c507d3ac7eff4c81a7f6`. One pass takes about three minutes. `results.tsv` has one
row for each file: what its header expects, how each kernel ends, and how the kernels compare.

| | accept, 1,116 files | reject, 1,177 files |
| --- | --- | --- |
| accepted | 1,012 | 0 |
| refused by the axiom policy | 102, each accepted when `--allow-axioms` names them | 0 |
| rejected on meaning by the kernel | 0 | 1,073 |
| rejected by the shared reader, no kernel asked | 0 | 104 |
| input refused (declares a name under `Prim`) | 2 | 0 |
| limit, timeout or crash | 0 | 0 |

Both kernels give these numbers.

- 1,055 negatives that reach a kernel get the same error kind in the same definition from both.
- 18 negatives get another kind from the proved kernel, mostly a more general one (`TypeMismatch` for
  `ExpectedCofibration`, `AnnotationMismatch` for `ExpectedComposite`), at the same place. The new kernel gives
  the kind of the header in all 18. The kind alone does not show that the reason is the same, so `repairs.py`
  repairs the one fault of each file: both kernels then accept all 18.
- No file is accepted by one kernel and rejected by the other.

**Control:** a false statement put into `accept/signatures/Nat` turns it from accepted to rejected, and one repaired
negative turns from rejected to accepted, in both kernels. The script fails if either does not change, if a repair
is not accepted, if the kernels differ on a file that `repairs.py` does not list, or if the files that end otherwise
than their headers say are not exactly the known ones: the two `Prim` positives, and the 18 under the proved kernel.

## Limits

- The reader of the text format rejects 104 negatives (`Parse`, `UnboundName`, `AmbiguousName`,
  `NotStrictlyPositive`). Both kernels share it, so their agreeing on these says nothing about them.
- The two `Prim` positives are refused by `antt-core` itself, which takes no such name from any input.
- `surface/`, `calls/`, `matches/` and `native/` need the front end of `antt`, which has one kernel.
- On macOS only the new kernel runs: `antt-core --kernel proved` says that it runs on Linux alone. With
  `--kernels new` macOS 27.3 gives the new kernel's results file for file. The table is from ARM64 Linux, in a
  container on that machine.
- These are tests of the two kernels, not a proof that they agree.
