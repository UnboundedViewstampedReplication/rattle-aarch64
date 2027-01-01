# One hour of mixed work

`soak.rt` runs four new threads a round. Each fills and empties a `HashMap` and a `BTreeMap` with
buffers of up to 2 MiB, writes, renames, reads and removes a file, and sends up to 20,000 bytes over
a loopback connection to a fifth thread that answers with their sum. Every buffer, file and answer is
checked, and the first wrong one ends the run. `check.py` samples memory and descriptors once a second.

```sh
python3 -B linux-arm64/soak/check.py --rattle PATH   # an hour; --seconds N for less
```

The control has the server spoil one round's answers, which the client has to report as the first
failure. The build is `--unproved` and the generator is the default one. This is a test of one
workload, not a proof, and it makes no memory maps of its own besides the allocator's and the
threads' stacks.

With equal work each round memory stays level, and with random sizes it varies. The soak reports the
median resident memory of the second and the last tenth and doesn't fail on a rise.

On an ARM Linux machine of GitHub (kernel 7.0, 4 KiB pages, 4 processors) the hour passed: 218,516
rounds, 874,064 checked answers, no failure. Peak resident memory was 36,760 KiB, with a median of
34,264 KiB in the second tenth and 34,964 KiB in the last, and at most 6 descriptors and 6 threads were
open. The control was refused ([run 52349776217](https://github.com/parasxos/rattle-arm64/actions/runs/52349776217)).
