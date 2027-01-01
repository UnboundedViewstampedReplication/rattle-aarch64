# Which address keeps the tag?

In the two returns recorded by Open Rattle, the top byte of the new PC
was zero. The source registers kept their tags, `2a` and `ff`. The store
pair wrote 16 bytes at the original address, then advanced X30 by 48.
X30 went from `3a003000000010e8` to `3a00300000001118`, keeping `3a`.

Run the offline check from the repository root with Python 3.7 or newer.

```sh
python3 -IB community/tagged/check.py
```

[check.py](check.py) combines the [original 35 rows](../README.md#first-experiment)
with [five observations](tagged.tsv) from the Open Rattle contributors under
[Apache 2.0](../../LICENSE). The reconstructed file matches the pinned
[cases.tsv](https://github.com/openrattleorg/rattle/blob/3e4221258aa79774cf75fef1bacf8c07b4f97cb3/arm64-model/test/hardware/cases.tsv)
by SHA256. The [recording notes](https://github.com/openrattleorg/rattle/blob/3e4221258aa79774cf75fef1bacf8c07b4f97cb3/arm64-model/test/hardware/README.md#tagged-addresses)
describe the AArch64 Linux environment.

For the five extra rows the script predicts the result from the instruction
word and initial state. It clears the top byte only when computing the
return target or the memory address. It compares all reported registers,
flags, the exact PC, the full 256 bytes where present and the `ok` result.

| Instruction | Observation |
| --- | --- |
| `ret` | PC ends in `0808`, X30 keeps its tag |
| `ret x5` | PC ends in `080c`, X5 keeps its tag |
| `ldr x14, [x18]` | X14 reads `106a78ed4100514d` at byte 144 |
| `str x27, [x19, #48]` | X27 goes to byte 200, X19 stays unchanged |
| `stp x24, x17, [x30], #48` | X24 and X17 go to bytes 232 and 240 before writeback |

Offsets count from zero in each recorded window. These rules cover just
the five words and their recorded inputs. The check runs no machine
instructions from the file and makes no prediction for the original 35.

## Compare a model on all 40 rows

```sh
python3 -IB community/tagged/check.py --inputs > inputs.tsv
python3 -IB community/tagged/check.py --export > reference.tsv
python3 -IB community/tagged/check.py reference.tsv
```

The last command checks the file format against the reference. For an
independent comparison, give the model only `inputs.tsv`. Append its
[`out`, `memout` and `end` fields](../README.md#compare-another-model)
to each input and pass that file in place of `reference.tsv`. The comparator
accepts any row order and reports the first difference by ID and field.
