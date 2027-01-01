# The last step of O3, for AArch64

The twin of [`codegen/optimizing/x86/assemble`](../../../codegen/optimizing/x86/assemble). It has the crate name `x64_assemble` and the same public items (`assemble`, `places::Places`), so `o3_emit` compiles against it unchanged. Its proofs aren't complete (`aarch64/proofs/o3_assemble`).

`assemble(code, id, places, bytes, image)` writes one function's items as AArch64 code. Layout, selection and allocation still speak x86-64's instructions (`x64::Op`, with the registers that have those roles, as in [PORT.md](../../PORT.md)), and each is lowered here.

| File | What it has |
|---|---|
| `src/lib.rt` | `assemble`: settles the function, copies its words, fills in the jump tables |
| `src/walk.rt` | The rounds that settle each item's length and what is known at each label |
| `src/control.rt` | Jumps to a label, and the words that `o3_emit`'s `relocate` fills in: a call, a jump, a conditional jump and the address of a symbol or of the pool |
| `src/places.rt` | `Places`: the length of each item, and where each label stands |
| `../../lower` (`x64_lower`) | The lowering of each `Op`, `Sync`, `Ret` and the rest, and the tests of the flags. Its floats, shared words and the four bit operations on vectors are written by this unit |

## What `assemble` is written to do (tested, not proved)

- Every item is a whole number of words, and `places.sizes[k].len` is its length in bytes.
- A line that waits for an address is written as `o3_emit/src/line.rt` says, with its distance at zero: `bl`, `b`, a branch on the opposite condition over a `b`, `adrp` and `add`, and `adr` for the pool. `relocate` fills in or lists the last word, or the last two.
- A conditional jump to a label is one word, which reaches 1 MiB, or a branch over a `b` that reaches 128 MiB. Every one starts as the second and becomes the first between rounds, which only brings places closer.
- An entry of a jump table is the distance from the table's label to the target's, as on x86-64. `AddrOf` is an `adr`, so a function whose table is more than 1 MiB away is refused.
- A function is refused where one item can't be written: the outcome names its position in `detail`. The causes are `Why` of `x64_lower`, which a sweep counts.

## The flags

x86-64 code tests flags that an earlier instruction set, and AArch64's are not the same after every instruction (see `x64_lower`). Layout leaves such a test after a label where only one jump reaches it. So `walk.rt` keeps a `Lower` (what each instruction left), and takes the state at a label to be the join of the state before it, if it falls through, and the state at each jump to it, until the states stop changing. A test with no state is refused, and so is the function. A target of a jump table has no state. `wanted`, which says whether anything reads an instruction's flags, comes from `x64_lower::flags_wanted`.

## What is lowered here, and how it differs from x86-64

- Floats are the low bits of a vector register, as on x86-64. A scalar step clears the bits above the float, where x86-64's three-operand forms keep the first operand's, and nothing reads them. A NaN that an operation makes has AArch64's bits.
- `ucomis` is `fcmp`. After it `A`, `Ae`, `B` and `Be` are `gt`, `ge`, `lt` and `le`, which are false and true for a NaN as x86-64's are. `E` is `eq` or `vs`, and `Ne` is `ne` and `vc`.
- A conversion to an integer gives the most negative number for a NaN and for a number out of range, as `cvttsd2si` does. It spoils the flags, so a test after it is refused.
- `Inst::Sync` is `ldar`, `swpal`, `ldaddal` and `casal`, which are of ARMv8.1. They order each other and nothing else. `Target::ReleaseStore` and the fence are exchanges (`swpal`) of `o3_emit`'s writing, which order more than a release needs.
- `Item::Enter` and `Item::Leave` (from `x64_asm`'s twin) lower `sp` by `size` and keep `x30` in the word at `size - 8`, or put it back. The size is a multiple of 16 below 2 GiB, and a large one goes through `x16` and `x17`. They keep the flags.
- `Push`, `Pop`, `Item::Call` and the other items that `o3_emit` spells out first are refused, and so is a `Vector`, `ShiftLanes`, `Pshufd`, `Signs`, `MixLanes` and `Long` operation (`Why::Unlowered`) and a division of `rdx:rax` whose `rdx` is not known (`Why::WideDivide`).

## What was tested

`src/tests.rt` has tests of the words that items come to (`x64_assemble_run`). `tests/` runs the function on AArch64 Linux against an x86-64 reference, as `x64_lower/tests` does: `tests/run.sh [SECTION...]` builds `assemble_words`, a Rust program that reads items and prints the words that `assemble` writes, puts them in a C program that sets the registers, the float registers and the memory, and compares every register, every float and each byte that `tests/refx.py` wrote. The sections are `compares` (every test after `ucomis`, as a jump, a `set` and a `cmov`, of both precisions, with NaNs and zeros of both signs), `arith` (the four operations, the root and the five roundings, `fma`), `convert` (integers, floats and back, at both sizes), `moves` (loads and stores of floats and vectors at 15 forms of address, and the bit operations), `sync` (each step at each width and form of address), `flow` (flags across labels, loops, far jumps, jump tables), `frames` (`Enter` and `Leave` at six sizes with and without the link, and the stack check's `lea` from `rsp` up to 2 GiB) and `conds` (every test after `cmp`, `sub`, `add`, `and`, `xor` and `or`, near and far).

Not covered: memory order (no test here can show it), what `o3_emit` makes of the placeholder words (its own tests), a function of 1 MiB or more beyond the one far jump case, and the two-round pass on a function with many labels (it is only run on small ones).

## What a proof rests on

`assemble`'s ensures `slice` and `labels` are not proved yet. The theorem of `o3_emit`
(`aarch64/proofs/o3_emit`) rests on them.
