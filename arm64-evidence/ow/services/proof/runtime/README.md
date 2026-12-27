# Production syscall handoff diagnostic

After running the [production service generator](../../README.md#reproduce),
check its unlinked wrapper binaries with the following command.

```sh
python3 -IB arm64-evidence/ow/services/proof/runtime/check.py "$w/out/linux"
```

The check requires a single SVC per selected wrapper, the right X8
number and SVC tag, and a move of X0 to X9 after returning. It looks for
a DMB ISH immediately before and after the trap. Exit 0 means the
instruction pattern is present throughout. Exit 1 means missing barriers.
Exit 2 means invalid inputs or an unrecognized wrapper shape. This checks
the bytes at each trap. It does not prove a control path reaches them,
or that a barrier pair suffices for Linux memory ordering.

The recorded production generator output gave **exit 1**.

```text
wrappers=93 bracketed=0 missing_pre=93 missing_post=93
```

The [production emitter](../../../../../rattle/compiler/backend/aarch64/runtime/src/linux.rt#L54-L87)
promises 8 bytes for the raw call and 12 for either returning form.
[RawCalls and CallsNamed](../../../../../rattle/compiler/backend/aarch64/runtime/specs/Routines.antt#L52-L60)
fix the instruction order. The
[plain](../../../../../rattle/compiler/backend/aarch64/runtime/theory/lemmas/Requests.antt#L127-L147)
and [tagged](../../../../../rattle/compiler/backend/aarch64/runtime/theory/lemmas/Named.antt#L49-L82)
proofs use the instruction immediately after the number load as the trap.
The startup barrier after ignoring SIGPIPE does not bracket ordinary calls.
Adding two barriers would require 16 and 20 bytes respectively, updates
to the exact fragments and their consumers, and new ordering proofs.
The [Linux chip model](../../../../../rattle/compiler/backend/aarch64/model/a64-linux/OVERRIDES.md)
also assumes TSO memory. The isolated fenced handoff proof therefore
leaves this production obligation open.
