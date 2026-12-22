# The table runtime on AArch64

The twin of `compiler/backend/abi/tables`, with its crate name `tables` and its public items. Read that README for what the runtime does. What is proved: by the rules of `assembly/src/Rules.antt`, the procedures' lines do what the procedures say and are safe (`assembly/src/Proofs`, `entrance_is_safe` in `Proofs/Procedures.antt`). `specs` states the listings and the two stubs, and `lemmas/Running*` runs the lines on the native machine. Not proved: that the Rust of `src` writes the code of those specs, that the instructions that `Machine.expand` names follow `Rules` beyond what `lemmas/Running*` shows, and `Print`, which the tests read back with GNU as. The x86-64 crate's theorem covers x86-64 only, and `compiler/backend/aarch64/PORT.md` has this port's conventions.

## What is here

| Folder | What it has |
|---|---|
| `assembly` | The runtime's procedures, in AnTT. `Compile` turns the language of `abi/tables/runtime` into lines, `Machine` says which instructions each line is, and `Print` writes them as Rattle constants. |
| `listings` | The crate `table_listings`, whose header is `line.rt`. `generate.sh` appends the printed listings, and writes it to `rattle/build`. |
| `src` | The crate: `line.rt` assembles a listing, `routine.rt` makes the object, and `stubs.rt` has the two routines that are written by hand. |
| `tests` | Assembles the listings with GNU as and runs them. See below. |

## How it differs from x86-64

- Registers are those of PORT.md, so `rdi`, `rsi`, `rdx` and `rcx` are `x0` to `x3`, `rax` is `x9`, `r11` is `x7`, and the six temporaries are `x3`, `x1`, `x0`, `x4`, `x5` and `x6`. A routine may also change `x16`, `x17`, `x30` and the flags.
- AArch64 has no red zone, so nothing is kept below `sp`. A caller lowers `sp` by a frame of 112 bytes and writes its callee's arguments there. The frame's first word holds the return address, which `bl` leaves in `x30`, and its variables follow. A procedure starts by saving `x30`, and ends by loading it again.
- The entrance keeps its own return address above the scratch words, which lie above the frames. The routines use at most `Reserve.stack_bytes` = 3904 bytes, within the 4112 that compiled code keeps below the stack's limit.
- A division by a number that isn't a power of two is `udiv`, and a remainder is `udiv` and `msub`. No register is set aside for them.
- A word of the cache that other threads fill is read with `ldar`, since AArch64 doesn't order loads as x86-64 does. A `lock cmpxchg` is `casal`.
- A line that needs a number, or an address that an `ldr` can't name, builds it in `x16` or `x17`. The offsets that fit are from -256 to 255, or a multiple of the size up to 4095 of those.

## Building and testing

`generate.sh` needs antt, and is what `generate_sources` in `bootstrap/steps.sh` runs on AArch64:

    [ "${RATTLE_BACKEND:-x86_64}" != aarch64 ] || compiler/backend/aarch64/tables/generate.sh

`tests/run.sh` runs on an AArch64 Linux machine with antt, python3, gcc and GNU as. It reads the printed text again with `tests/to_gas.py`, so a mistake in the printer shows there, and makes two programs from `tests/harness.c`:

- One runs `READ_VARIANT` and `WRITE_TAG` from `src/stubs.rt` against C code that does what the x86-64 ones do.
- The other runs the procedures of `tests/antt`, which use every form of the runtime's language, and some of the runtime's own. It also runs the deepest chain of calls on a stack of exactly `stack_bytes`, and on one that is 16 bytes less, which has to fault.

The listings never touch `x8` or `x18` to `x29`.

`check.sh` checks `specs/` and `lemmas/`, and runs `tests/stubs/check.py`, which says that the listings of
`specs/Stubs.antt` are the two routines of `src/stubs.rt`, both as written and as the compiler emits them.
