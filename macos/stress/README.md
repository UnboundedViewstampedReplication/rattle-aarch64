# Killing a busy host

```sh
RATTLE_PREFIX=/path/to/rattle python3 -B macos/stress/test_stress.py
```

A [keyed host](../keyed) takes payments on four keys while versions are
switched and receipts are written to a local file. It is killed with SIGKILL
when it reaches each phase: a request that has run, one that is committing or
committed, a switch in progress or done, a receipt before and after it is sent.
Every transaction and every write of the sink is slowed by 50 ms.

After a restart the test compares what was acknowledged with what is stored:
no acknowledged request or version is missing, no receipt is asked for or sent
twice, and at most one receipt, the one in flight, waits for the owner. It
prints the counts for each phase. A request committed but not yet answered at
the kill is in the state, so a client that sends it again adds it twice.

It also kills the [page](../page) between the two files of an editor's
write-back and requires the next start to finish it.

The last step plants a lost commit and a repeated receipt and requires both to
be reported.

Limits. These are process kills and delays put in by the test, on one Mac and
its disk. Power loss, a failing disk and a full disk are not tried. It is a
test, not a proof.
