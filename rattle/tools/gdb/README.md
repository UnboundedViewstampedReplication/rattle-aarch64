# Backtraces in gdb on AArch64

An executable has function names but no unwind tables. On AArch64, an O3 function compares the stack with its limit and branches before it makes its frame, and gdb stops reading a prologue at that branch. So `backtrace` often ends after one or two frames. `unwind.py` reads the prologue itself:

```sh
gdb -x tools/gdb/unwind.py ./app
```

It answers only for a function that starts as O3's do. Dev and baseline frames are left to gdb. An inlined function still has no frame, and a call that became a jump has lost its caller. With foreign code or a function whose frame is too large for one `sub`, a trace may still end early.

`//tools/gdb/tests:unwind_test` checks it on `tests/stack.rt` built at O3, on a machine with gdb. `tests/check.sh` also runs by hand, and with `/dev/null` in place of the unwinder it fails:

```sh
rattle build --unproved -O3 --crate-name stack --output /tmp/stack ... stack=tools/gdb/tests/stack.rt,core,std
tools/gdb/tests/check.sh /tmp/stack
```

This is not proved, and runs inside gdb, which runs the program. Use it in a sandbox, like the program itself.
