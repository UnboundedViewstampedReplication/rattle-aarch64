# What differs from `passes/common/executable`

- `specs/Optimized.antt`: adds `KeepsPlain`, that the new crates' program is plain where the old one is.
- `lemmas/Theorem.antt`: `optimized_build` takes it, since AArch64's theorem speaks of plain programs only.
- `lemmas/Hosts.antt`: AArch64's `IsHost` has no evidence or x86 feature fields.
