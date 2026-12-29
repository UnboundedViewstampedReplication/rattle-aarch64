# The objects of a specialized program

`lemmas/Objects.antt` shows what the objects that the specialized Quick driver links contain, against the program they
are built from (the source with the specialized functions, only the kept ones): a dropped function is not in it, each
kept one has code under its symbol, the table copies are the declared ones with their descriptors, and the statics and
thread locals match. Objects where a function has no code, or a table has no descriptor, don't pass. These are proved.

    bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/specialized:specialized_test

Limits:

- Objects only: nothing about the file that a linker or the Mac's writer makes of them, or about a process.
- The driver is the Linux one. No checked specialized build reaches the Mac.
- The compiler writes no objects. `tests/kept_objects/built.py NEW_FOLDER` builds one from a copy of the sources
  that does (`driver.patch`), which proves nothing, and checks that for its two samples its verdict writes the image
  that the unchanged compiler's verdict writes, and that linking the kept objects gives that image, byte for byte.
  `arm64-evidence/wc/relax/holds.py FOLDER --built OTHER IMAGE` then checks on a Mac that the image is the one that
  the Mac kit's checked Quick build of the same source wrote, and that the Mac file holds it.
  That these files are the lemmas' `objects` is what that run shows for those programs, not proved.
- Another start object may replace the runtime's if it meets `IsRuntimeWith` (`holds_program` asks no more).
- The Mac writer's stubs for system calls are not proved. `arm64-evidence/wc/relax/holds.py ... --controls` checks
  one file at a time, and refuses a call sent past its stub and a stub that returns to the wrong place.
