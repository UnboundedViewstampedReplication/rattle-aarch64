# State migrations and switches between programs

`specs/Lib.antt`: an old state is split into the new one and a rest that is kept, so a schema may
drop something. `IsReversible` holds the two laws: back after there is the same old state, and there
after back is the same new state and rest, where the two fit. From them, `two_moves` says that a
move there and back changes nothing, and `view_is_kept` that the view is the same over any number of
moves. The example keeps whole units and has the cents as the rest. `is_lossy` shows that the units
alone don't say the old state, and `needs_less` and `view_needs_less` that the second law and the
view fail for a rest of 150 cents.

`specs/Trace.antt`: requests for several keys, switches to a new program and undos, in one order. A
key's state changes shape at its next request. `follows` says that each request gets the answer that
the old program alone would have given, and `restores` that after an undo each key's next request
finds the state that the old program would have had. Both assume `Simulates`: a relation of the two
programs' states that each request keeps, with equal answers and a way back. `units_follow` proves it
for the example. For an edit that answers with the cents, `wrong_answers` has the trace on which it
differs, and `no_relation` says that no relation makes it follow.

These are statements about functions and a list of events. No program is shown to run such a list:
locks, two requests at once, a request that fails and a switch in the middle of a request are outside,
and so is the server in `macos/page`.

```sh
bazel test //examples/migration:migration_test
```
