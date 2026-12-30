# A generic array on the stack of shared code

`held.rt` calls itself with a type twice the size each time, so one body serves every type, behind a
wrapper that takes room for its `[T; 3]` when it runs. The check builds it at baseline, Quick and O3,
runs it, and compares what it prints with what Rust's layout gives. At each level a copy with one write
dropped must fail.

    python3 -B macos/held/check.py --rattle COMPILER

It is a test, not a proof.
