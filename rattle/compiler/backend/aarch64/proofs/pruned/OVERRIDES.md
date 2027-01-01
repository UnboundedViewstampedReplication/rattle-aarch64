# What differs from `passes/prune/executable`

- `specs/{Pruned,Hollowed,Vacated}.antt`: `PrunedBuild`, `PruningBuilds`, `HollowingBuilds` and `VacatingBuilds`
  take `KeepsPlain`.
- `lemmas/{Theorem,Crates,Hollowed,Vacated}.antt`: pass it on to the theorem about the new crates.
