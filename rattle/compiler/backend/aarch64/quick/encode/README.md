# The encoder of the quick generator for AArch64

The twin of `codegen/quick/src/encode`. It has the same functions and the same shapes, so the quick generator's `emit` calls it as it called the x86-64 one: `words`, `floats`, `control` and `vectors`, an `Encoder` with `jump`, `bind`, `jump_from_rare`, `is_used`, `is_empty`, `clear` and `finish`, and `Rm`, `direct` and `memory`. A register is x86-64's number for it (a float register is 16 plus its number), a condition is x86-64's number for it, and `finish` gives the code and its relocations. Nothing here is proved.

It is the shell, not a lowering: [`../../LOWERING.md`](../../LOWERING.md) says who lowers what. Each function of `words` and `floats` builds the `x64::Op` that its x86-64 instruction is, and gives it to `x64_lower` (`aarch64/lower`), which writes it as AArch64's and says what it left in the flags. What is quick's alone is here: the label and jump table, the sizes of jumps, the code that moves out of line, the routes, the jump table, the relocations, the saves of a frame, and the stack check.

`src/lib.rt` has the `Encoder`. `shapes.rt` turns the generator's numbers into `x64`'s types. `finish.rt` gives each jump its size and writes it. `outline.rt` and `routes.rt` are the x86-64 crate's, with the contracts gone: they work on offsets and say nothing of sizes. `words.rt`, `floats.rt` and `control.rt` are the instructions, and `vectors.rt` declines.

## Jumps and flags

- The code is written with no jumps. A jump is a place in it, and `finish` puts each in as nothing (it goes to the next word), one word (`b`, or `b.cond` within a megabyte), or two (`b.opposite` over a `b`), or one word in a table. A branch to a symbol is `b` or `bl` with a `Branch26`, and an address is `adrp` and `add` with a `Page21` and a `Low12`.
- A condition is x86-64's number for it, and `jump` asks `x64_lower` for the test of AArch64's that holds where it does, as the last instruction left the flags. A test that is one condition is one jump, a test that is either of two (`be` after an add, `e` and `ne` after `ucomis`, and `le` after a `test`) is two jumps to the same label, `a` after an add has to go over a jump of its own, so the encoder declines it, and so does a test of the parity flag but after `ucomis`.
- The state of the flags is `x64_lower`'s. A label, a call and an atomic operation leave nothing known of it, so the test that follows must come from an instruction after the label. Keep each compare right before what reads it, as the generator does.

To decline is to set a flag: `finish` gives `None`, and the generator leaves the function to the baseline one. Nothing wrong is written. The causes are `x64_lower`'s `Why`: a test of flags that nothing left, the parity flag, a carry that a shift or a count of bits lost, an `adc` that has no carry to take in, a division of `rdx:rax` whose `rdx` isn't 0 or the sign of `rax`, and a form that it has no instruction for. A width of 1 or 2 is only for loads, stores, extensions, and compares and tests with a number; `load_vector` and `store_vector` take memory with no index; `vectors` declines all.

## What differs from x86-64

- A table jump (`control::enter_table`) takes the number of the entry in `rax`, and each entry (`jump(ENTRY, label)`) is one `b` of 4 bytes.
- A frame is 16-byte aligned, and the return address is in `x30`. `control::push` and `pop` use a 16-byte slot, and `push_pair`, `pop_pair` save two registers (`LINK` is `x30`). `check_stack` is a signed `cmp` and a `b.lt` to `Overflow`.
- A division by zero, and the most negative number divided by -1, stop with `brk`, which is `SIGTRAP`, where x86-64 faults with `SIGFPE`. A 32-bit `idiv` is preceded by a `cdq`.
- `set_byte` writes the low byte, as `setcc` does. The generator clears the register first, and then `x64_lower` writes all of it.
- `store_release` is `stlr`. `sync(ATOMIC_LOAD)` is `ldar`, and `sync(SWAP)`, `sync(FETCH_ADD)` and `sync(COMPARE_SWAP)` are `swpal`, `ldaddal` and `casal`: they order as the sequentially consistent instructions do. `control::fence` is `dmb ish`.
- A NaN that a float operation makes has AArch64's bits.
- `Encoder::native` writes one of AArch64's instructions as it is. If it sets the flags, the next test is taken as after that instruction, and nothing is known of the registers.

## Tests

`tests/src/main.rt` writes the code of each case. `tests/run.sh` writes `src/semantics.rt` (it is not in git: 20,000 lines from `semantics.py`), builds the program with Bazel, and runs three checks, on AArch64 Linux, in the `rattle` container if this isn't one (the top of the file says how):

- `check.py` assembles the expected text of each case in `cases.tsv` with the GNU assembler, and compares words and relocations: stacks, calls, branches below and above a megabyte in both directions, code that is moved out of line with its relocations, tables, a stack check.
- `run.py` runs the code in `cases.tsv` that is runnable, on the core: far branches, loops, out-of-line code, a table, a far `b`, a stack check.
- `semantics.py` writes `src/semantics.rt` (`semantics.py rust`) and runs its cases on the core, on over a million vectors, against what x86-64's instructions give, worked out with Python's integers and floats: every flag and condition after each setter, as a `setcc`, a jump and a `cmov`, and which of them decline; `adc` and `sbb` after each setter; division and remainder in 4 and 8 bytes, signed and not, with their traps; wide products; shifts, rotations and counts; compares of bytes and halves; addresses with an index, loads, stores and extensions at each scale; atomics; vector copies; and the float operations, conversions and compares, with NaNs and zeros of both signs. A case that `x64_lower` refuses has to be one that `semantics.py` says it refuses.

The tests of the instructions themselves are `x64_lower`'s (`aarch64/lower/tests`). These check that the shell gives it what quick means.
