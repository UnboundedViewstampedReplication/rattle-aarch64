# Snapshot and restore for typed state

```sh
python3 macos/snapshot/generate.py macos/snapshot/demo/types.rt State -o macos/snapshot/demo/snapshot.rt
```

writes `snapshot(&State) -> String` and `restore(&str) -> Option<State>` in
Rattle for the types that file declares: structs with named fields, enums with
unit or tuple variants, integers, `bool`, `String`, `Vec`, `Option`, `Box`,
tuples, `Rc` and `Rc<RefCell<..>>`. An object reached twice is written once, so
it is one object again after a restore, and a ring through a `RefCell` closes.

A field that holds an open resource, a borrow, a raw pointer or a handle to
something outside the state is reported with its path and reason, and nothing
is written. So is every type it does not know, maps and `Weak` among them.

`RATTLE_PREFIX=/path/to/rattle python3 -B macos/snapshot/test_snapshot.py`
round-trips [the demo](demo), checks sharing and the ring by writing through one
name, and feeds `restore` damaged text.

Limits: a test, not a proof. Types are read from one file, by their text: no
generics, aliases or modules. The fields have to be visible to the module. A
value borrowed mutably during `snapshot` panics. Sharing is tracked by address
within one snapshot and one declared type. Very deep structures can overflow
the stack.
