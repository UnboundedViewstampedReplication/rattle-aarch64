# Retries of a verified O3 build

```sh
python3 tests/o3_retries/injected.py /tmp/o3-retries
```

A verdict at O3 whose build fails is tried again with less. The script makes the
first one, two, three and four tries of a copy of the compiler fail at the link,
and reruns the Bazel verdict action of a small program with each. It checks that
one to three failures still give a verdict and the right output, from the second,
third and fourth try, that four leave no executable, and that `--no-fallback`
leaves none after one. It also has each verdict write its `--transformed` MIR, and checks that
the file after three failed tries differs from the first try's.

Limits: only a link failure is injected, so the ladder for a failed copy of a
function (`UnusableCopy`) isn't run. The theorem files are those of the unchanged
build. The injection is in the copy only.
