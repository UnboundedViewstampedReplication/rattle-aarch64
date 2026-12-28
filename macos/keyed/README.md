# Migrating keys one by one

[keyed.py](keyed.py) keeps a state per key for a program that follows
[macos/live.py](../live.py). A request runs outside any database transaction and
is pinned to the version that was current when its turn came. Each key serves
one request at a time, first come first served. `switch` and `rollback` wait for
nothing: a key is migrated by the current program's `migrate` at its next turn.

`RATTLE_PREFIX=/path/to/rattle python3 -B macos/keyed/test_keyed.py` holds a
request across a switch and a rollback while another key goes on and a second
request queues, then runs 45 requests with versions changing under them and
checks every increment.

## Effects outside the program

With `effects=True` an action prints `{"state":..,"effects":[..]}`. The host
commits both together and `dispatch` sends what is pending, in order, marking
each before and after. A host that dies between the two leaves it in review: it
is not sent again, and its key's later effects wait, until the owner `decide`s
"resend" or "done". So does a send whose confirmation the storage refused.
Effects of a rolled back version wait the same way. A trial sends nothing.
`test_effects.py` kills a real host process before dispatch and before
confirmation, with a local receipt file as the outside world.
[macos/recovery](../recovery) kills it at every call to its storage.

This is at-most-once without the owner, not exactly-once: no journal can learn
whether an unconfirmed send arrived. It covers only effects a program asks the
host for; a program that writes or calls out itself is not caught here.

Limits: a test, not a proof. One host process: the order lives in its memory,
and a second writer is refused at commit, not queued. A key whose migration
fails keeps its state and refuses requests until the version changes. Every
version has to migrate the state of any other that may be current. A request
that dies after its program ran wrote nothing; its outside effects, if any,
happened.
