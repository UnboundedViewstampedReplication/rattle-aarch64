# What differs from x86-64's text

The files of `src/` are links to `refinement/function/tests`, but for:

- `src/Entry.antt`: `well_formed` gives `stack_ends`, which AArch64's `IsWellFormed` asks for.
