# The first call where two runs differ

[score.rt](score.rt) reports each helper call as it returns. [diverge.py](diverge.py) records a
run with its input and compares two records:

```sh
export RATTLE_PREFIX=/path/to/rattle
python3 -B macos/diverge/test_diverge.py
```

The test builds the program and a copy with one helper changed, runs both on the same numbers and
requires the report `call 6, bonus(3, 0): returned 9 in the first run and 12 in the second`. A
comparison is refused for different inputs, a run that failed, a record without its end line or
with missing calls, and a record changed after it was written.

Limits: only the functions that call `seen` are observed, and the source has to be written that
way. Calls are numbered as they return, so an inner call comes before its caller. The first
observed difference need not be the cause. One thread.
