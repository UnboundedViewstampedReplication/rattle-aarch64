# The calls of a Mac program

[table.tsv](table.tsv) has one row for each system call number that the Mac runtime answers: the library's
wrappers of that number, the Darwin functions that its code can reach, the source text of its case, what it can
do to descriptors, how errors come back and whether a Mac proof chain may move it.

    python3 -B macos/host/test_table.py

reads each column again from the shim, `gate.s`, [calls.tsv](../observe/calls.tsv), the runtime's `calls.rt` and
`Trusted.antt`, so a case without a row, a row without a case or a changed column is named.

`macos/bootstrap/build.py` refuses to make a Mac file of a program that names a call outside the table: a
wrapper whose contract is of Linux only, a `system_call` of its own that the table lacks, or `linux::*`.
`--any-call` builds it as before; such a call then ends the program with status 125.

`fchownat` and `fchown` are answered by the runtime and covered by no theorem: they are not in the profile and a Mac
proof chain does not move them.

This is a rule of the build tool, not of the language. No contract changes. A packaged kit that holds the build
script without this folder builds as before.

Limits: the check reads the program's source text and its `mod` files, so it does not see a name brought in
by a macro, by another crate's re-export or by a renamed import of a single call; it does not see the calls that
the standard library makes for the program. The functions and the effect of a row are what the compiled shim can
reach, error paths included, measured with the SDK of macOS 27; `fcntl` rows depend on the command. Wrappers
listed as `untested` are answered and have no test.

## The supported profile

The wrappers that the table marks `supported` or `partial` are the profile. `profile.py` writes one theorem for
each statement about them, in
[macrun/profile](../../rattle/compiler/backend/aarch64/proofs/refinement/macrun/profile/src/Lib.antt):
the registers that the library's wrapper passes are those of the call's signature; the signature accepts just
the arguments stated; the model of descriptors gives, copies or closes a number just where stated, and only where
the table's code can. `Lemmas/Moved.antt` of `macrun` holds the calls that a Mac proof chain moves to
`Trusted.antt`'s list.

    python3 -B macos/host/test_profile.py ANTT

checks the theorems with the `antt` given, and that an altered permission, argument kind or descriptor effect of
the logic is refused. The same theorems are the Bazel target `.../macrun/profile:profile_test`, and the library's
wrappers are checked against the signatures by `//library/std` as on Linux.

Limits: the permissions and effects are stated in `profile.py`, from the Linux model; the theorems say nothing
of what macOS does. The standard library's proof steps do run on a Mac, for the Linux target that they are
about ([record](../../arm64-evidence/mac-proof-replay/README.md)).
