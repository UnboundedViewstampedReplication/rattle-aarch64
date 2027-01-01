# LLVM from the compiler's MIR, a small experiment

Nothing here is proved, and nothing here is part of the compiler. `println!` and `std`'s own code
aren't translated: a C `main` prints the result. The table behind a `dyn` call is the translator's
own array, indexed by the method number that MIR names, not the table that the compiler builds.

[translate.py](translate.py) lowers the MIR that one function of [example.rt](example.rt) reaches
into LLVM IR: a generic function at two types, a padded struct, an `Option` in a niche and one
`dyn` call. The MIR is the compiler's saved file from its `mir` step, printed by
[mir-text](../../arm64-evidence/validate/dump/main.rt) with `--layouts`. Sizes, alignments, tags
and field offsets are what the compiler's own `backend/abi/layout` crate computes there.

One command compares it with native Rattle at both levels. It needs a Rattle installation for this
Mac and a folder that doesn't exist yet:

```sh
python3 -B macos/llvm-mir/check.py "$KIT" /tmp/llvm-mir
```

It refuses a generic left unresolved, a statement that the translator doesn't have and a field
moved outside its type, and it sees another answer after a field offset is moved.

## Limits

One program. Calls go to functions whose MIR is at hand, with no generic argument taken from a
table. Arithmetic is wrapping addition, subtraction and multiplication. Whatever else the MIR
holds is refused by name. A finite set of equal answers is not an equivalence.

How far this is from the compiler's support crates, counted over `limits`, `base/stack`, `base`,
`encoding`, `mir`, `lemmas/std` and `lemmas/goals` (1337 functions, 156 of them generic):

1. They use 11 kinds of statement and 13 kinds of value.
2. Of the statements, `loop` and `exit` aren't handled here.
3. Of the values, `ConstValue`, `StaticPointer`, `Unary` and `Intrinsic` aren't handled here.
4. Those are mostly mechanical.
5. The real gap is `std`: these crates call into it, so atomics, system calls, the allocator and
   drops would need translating, or linking through Rattle's calling convention with its stack
   check. That is a second compiler back end.
