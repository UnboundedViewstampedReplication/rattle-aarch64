# Repeated runs and votes

`twice` runs a closure two times and returns what both runs gave, or the two results. `majority` runs it three times and returns what two of them gave, if there is such a result.

The contracts are about any result type with `Eq`. A disagreement means two runs that gave two different values. A returned value is one that a run gave and that another run's result equals. `None` means that each two of the three results differ. `specs/Lib.antt` states this in terms of the closure's own postcondition.

```sh
bazel build //examples/vote
```

Limits: a fault of the hardware is outside the theorem, since the model's processor computes rightly. So for a closure with one possible result the theorem gives no disagreement. It isn't proved to end, and a run may panic if the closure may.

## The runs in the machine code

The theorem would also hold if a compiler merged equal runs. This checks an optimized AArch64 Linux build of the test for them:

```sh
python3 -B examples/vote/count_runs.py tests ::digest checked_digest=2 voted_digest=3
python3 -B examples/vote/count_runs.py tests mul checked_scale=2 voted_scale=3
```

With `-O3`, alone and with `--whole-program`, it found 2 and 3 calls of a function, and 2 and 3 multiplications of a run that is copied into the vote. Without `black_box` in `src/lib.rt` there was one multiplication in each, so the script refuses that build. This is a look at one executable, not a proof about the optimizer. A run with no input at all may still be computed once, or ahead of time.
