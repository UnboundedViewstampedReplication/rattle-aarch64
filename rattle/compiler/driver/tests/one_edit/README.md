# One edit

`bazel run //compiler/driver/tests/one_edit -- $PWD/library` changes one body of 1,024, then rolls it back. After each build it says how many bodies were processed again, and compares the crate's MIR with a clean build's. The unit of reuse is a batch: one edit processes the four bodies of its batch, and rechecks one.
