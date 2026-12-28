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

This is a rule of the build tool, not of the language. No contract changes. A packaged kit that holds the build
script without this folder builds as before.

Limits: the check reads the program's source text and its `mod` files, so it does not see a name brought in
by a macro, by another crate's re-export or by a renamed import of a single call; it does not see the calls that
the standard library makes for the program. The functions and the effect of a row are what the compiled shim can
reach, error paths included, measured with the SDK of macOS 27; `fcntl` rows depend on the command. Wrappers
listed as `untested` are answered and have no test.
