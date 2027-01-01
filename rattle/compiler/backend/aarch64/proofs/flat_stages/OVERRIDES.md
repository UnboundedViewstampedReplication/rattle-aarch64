# What differs from x86-64's quick stages

- `lemmas/Theorem.antt`: `has_no_wrapper` says that the empty code is aligned, since AArch64's `IsLoaded` asks it.
