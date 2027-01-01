# When does SUBS set V and clear C?

[Row 30](../../../arm64-evidence/wc/records/before.txt#L30) subtracts 1
from the smallest signed 64 bit integer. It overflows without borrowing,
so [NZCV ends at 0011](../../../arm64-evidence/wc/records/after.txt#L30).

Keep `SUBS X0, X1, X2` (`0xeb020020`), set X1 to `0x7fffffffffffffff`
and X2 to `0xffffffffffffffff`. Signed subtraction adds one to the
largest signed integer, so V is set. Unsigned subtraction needs a borrow,
so C is clear. [X0 wraps to 0x8000000000000000](after.txt) and NZCV
changes from [0110](before.txt) to 1001. All four flags flip.

The extra row was recorded on an Apple M2 Max, macOS 27.3 (26C62),
with Apple Clang 21.0.0. The [runner](../../../arm64-evidence/wc/oracle/hardware.py)
at `8fd514dabe4fe4755df4115114be32d0b5e32df6` checked all 26 linked
words and executed this single case. The two original recordings still
have 34 rows each. No M4 Max measurement is included for this extra case.

[Peter Marreck](https://github.com/parasxos/rattle-arm64/issues/83#issuecomment-8259802670)
independently predicted this M2 Max row offline using his unchanged Python
model. He hashed the prediction before fetching `after.txt`. All 13 state
fields matched byte for byte.

From the repository root, check both rows offline with Python 3.

```sh
python3 -IB community/m4-max/subs/check.py
```

On Apple Silicon with Xcode command line tools, capture a fresh row in a
new directory. Addresses can differ. The check compares all 13 output
fields against the expected result for that run's inputs.

```sh
out=$(mktemp -d)
python3 -IB community/m4-max/subs/check.py --native "$out/subs"
cat "$out/subs/before.txt" "$out/subs/after.txt"
```
