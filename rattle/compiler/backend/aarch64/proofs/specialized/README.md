# The objects of a specialized program

`lemmas/Objects.antt` shows what the objects that the specialized Quick driver links contain, against the program they
are built from (the source with the specialized functions, only the kept ones): a dropped function is not in it, each
kept one has code under its symbol, the table copies are the declared ones with their descriptors, and the statics and
thread locals match. Objects where a function has no code, or a table has no descriptor, don't pass. These are proved.

    bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/specialized:specialized_test

Limits:

- Objects only: nothing about the file that a linker or the Mac's writer makes of them, or about a process.
- The driver is the Linux one. No checked specialized build reaches the Mac.
- Another start object may replace the runtime's if it meets `IsRuntimeWith` (`holds_program` asks no more).
- The Mac writer's stubs for system calls are not proved. `arm64-evidence/wc/relax/holds.py ... --controls` checks
  one file at a time, and refuses a call sent past its stub and a stub that returns to the wrong place.
