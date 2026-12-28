# x86-64 instructions as AArch64's

`x64_lower` writes one `x64::Op` as AArch64's instructions. The O3 twin's last step (`o3/assemble`) uses it for every item of a function, and the quick twin may. Nothing here is proved.

O3 selects, allocates and lays out in x86-64's instructions, with the registers that have those roles ([PORT.md](../PORT.md): `Rax` is `x9`, `Rdi` is `x0`, and so on). This crate is the step from there to AArch64. It differs from the emit layer of [`../baseline`](../baseline) in two ways: a form that it can't give is a `Refusal`, which declines the function, where the layer panics; and what it knows of the flags travels in a `State` that the caller joins at a label, since in O3 a block may read flags that the block before it set.

## The use

```rust
let mut lower = Lower::new();                       // State::unknown()
lower.op(&mut asm, &op, wanted)?;                   // or lower.inst(&mut asm, &inst, wanted)
let test = lower.test(Cond::L)?;                    // Always, Never, If(c), Either(a, b), Both(a, b)
lower.branch(&mut asm, Cond::L, label)?;            // the jumps for it
lower.set_state(joined); lower.forget();            // at a label; after a call
```

- `State` is what the flags mean (`Flags`: `Subtracted`, `Added`, `Logical`, `NoCarry`, `Result`, `Floats`, `Product`, `Carried`, or `Unknown`), which registers hold 0, and whether `rdx` is `rax` spread by `cdq` or `cqo`. `State::after(&op, wanted)` says what an instruction leaves without writing it, so a pass can find the state at each label first. `State::join` is what holds where two ways meet. `flag_use(&op)` says whether an instruction reads, kills or passes the flags, and `flags_wanted(&uses)` is the backward pass over those (a jump, a label and a conditional jump count as `Reads`, a call and a return as `Kills`) that gives `wanted` for each instruction.
- `wanted` is false where nothing reads the flags that the instruction sets before the next sets them. Then a product, a shift, a count of bits, an `or` and an `xor` skip the flags, and a test after one is refused. True is always safe.
- A step may overwrite `x14` to `x17`, and the flags only where x86-64's instruction does. No register of x86-64's numbering maps to those four. Nothing writes `x8`, `x18` or `x22` to `x26`.
- A refusal leaves part of the instruction written. The caller drops the function.

## What the flags are

`flags.rt` has the table: for each state and each of x86-64's 16 tests, the test of AArch64's that holds where it does. A subtraction leaves `C` as the opposite of `CF`, an addition leaves it the same, a logic instruction leaves `C` and `V` clear, `ucomis` is `fcmp`, `imul` and `mul` set `Z` clear where the product spilled. Where one test has no one test (`be` after an add, `ne` after `ucomis`), it is two. A test of the parity flag is refused but after `ucomis`, and a test of the carry after `inc`, `dec`, a shift or a count of bits.

`adc` takes its carry in as AArch64 wants it, and makes it in `x15` where the last instruction left it the other way or elsewhere. At 8 and 16 bits a flag-setting instruction shifts both operands to the top of a register, so that the flags of a 64-bit operation are those of the narrow one, and `adc` and `sbb` are refused there.

## What differs from x86-64

- A division by 0, and of the most negative number by -1, stop with `brk` (`SIGTRAP`), where x86-64 faults with `SIGFPE`.
- `rdx:rax` divided takes one `udiv` or `sdiv` where `rdx` is known to be 0 or the sign of `rax`. Elsewhere an unsigned one is a long division in a loop, as AArch64 has no instruction for 128 bits by 64, and a signed one is refused.
- `pdep` and `pext` have no instruction: each is a loop that takes a turn for each one of the mask.
- Memory order is AArch64's. A plain load or store is plain.

## What is in which file

| File | What |
|---|---|
| `lib.rt` | `Lower`, and the dispatch over `Op` |
| `flags.rt`, `state.rt` | `Flags`, `Test`, `test_of`, `State`, `after`, `flag_use`, `written_by`, `named_by` |
| `ints.rt`, `memory.rt`, `operands.rt`, `words.rt`, `regs.rt` | moves, extensions, `lea`; `[base + index * scale + disp]`; the stack pointer in a copy; numbers and offsets; the role map |
| `alu.rt`, `shifts.rt`, `products.rt`, `choices.rt` | two operands and one, at each width; shifts, counts, `bt`; products and quotients; `setcc` and `cmovcc` |
| `floats.rt`, `sync.rt`, `vectors.rt` | the floats, `Inst::Sync` and the lanes, which other units write |

## Tests

`tests/run.sh [SECTION...]` runs them on AArch64 Linux. `lowering_words` is a Rust program that reads a case per line (x86-64 instructions as tokens) and prints the words that `Lower` writes, or the cause that it refuses. `cases.py` makes about 6,900 cases, puts the words in a C program that sets the registers and memory, runs each on 1 to 100 sets of values (85,000 runs), and compares every register and each byte that `reference.py` (an x86-64 model with the manual's widths and flags) wrote, or might have. Where the Rust has to accept or refuse, the case says so, and a refusal is counted by its cause.

The sections are `moves`, `alu` (each operation at each width with each operand form), `tests` (each state of the flags with each test), `carries` (`adc` and `sbb` after each other instruction), `stack`, `unary`, `shifts`, `counts`, `products`, `divides`, `choices` (`setcc`, `cmovcc`, `jcc` after each kind), `automatic` (the backward pass: an `imul` before a `cmp` makes no flags, one before a `set` does), `floatflags` (`ucomis` with NaNs and zeros of both signs), `scalars` (one float in a vector register)
and `paths`: a condition picks one of two ways that set the flags differently, and each of 14 tests
reads them after the join, by `setcc`, `cmovcc` and `jcc`. Its control turns one condition in the built
code of each case, which has to show.

### On a Mac

`python3 -B tests/mac.py --kit KIT [--seed N] [--out FILE]` builds `lowering_words` with the Mac compiler
and runs these cases and those of the emit layer on Apple silicon. It lists what ran for each form and
the forms that have no case. [The last table](../../../../../arm64-evidence/lowering-mac).

Not covered: the paths of `Lower::inst` that write no data (`Ret`, `JmpTo`, `CallTo`), and any instruction that traps (the division by 0 stops are written, and never run).
