# Hosted programs on AArch64

The twin of `abi/ffi/hosted`, with its crate name and public items. It links a program that calls foreign code: libc starts the program and its threads, an *image* has the foreign code, and our program is joined after it. It replaces the x86-64 crate in an AArch64 build (`compiler/backend/aarch64/overlay`), and uses the twins of `adapters` and `runtime`. Its proof rules out panics, as the x86-64 crate's does, and the theorem about executables doesn't cover what it makes. `lib.rt` has the steps.

| File | What it has |
|---|---|
| `table.rt` | The import table, and the object that holds it |
| `elf.rt`, `image.rt`, `program.rt`, `symbols.rt` | Reading the image, and joining the program to it. They are x86-64's, but that the machine is AArch64's (`e_machine` 183) and the table has to be 8-aligned |
| `boundary.rt` | The names that the program and the image know each other by. It is x86-64's file |
| `routines.rt` | The hosted `main`, the library's start, `spawn`, the stub of a foreign function, and the frame of these routines |
| `enter.rt` | `_enter`, the thread records, and what ends a thread |
| `ops.rt` | Instructions that AArch64 has no single form for |

## The import table

`imports` writes an ELF relocatable object, `ET_REL` with `e_machine` 183. It has one section, `.rattle.imports`, which is `AX` and 8-aligned. The system's linker makes the image of it, the foreign code and libc.

The table starts with the first code. In a program that is `main`:

| Offset | Word |
|---|---|
| 0 | `sub x19, x1, #8`, so `x19` is the stack pointer that Linux gave, a word below `argv` |
| 4 | `nop` |
| 8 | `adr x16, +16` |
| 12 | `ldr x17, [x16]` |
| 16 | `add x16, x16, x17` |
| 20 | `br x16` |
| 24 | A word of 8 bytes, for the distance from itself to `_start` |

The nop puts that word at a multiple of 8. `x0` to `x7` are as C gave them, so `_start` finds `main`'s environment in `x2`. A library's first code is the same without the first two words, and its `.init_array.00000` has a word with a relocation `R_AARCH64_ABS64`, 257, to the table, so libc's constructor runs it.

Then comes an entry for each import and export: a byte that says which (`0xf4`, `0xcc`), the name, a zero, zeros to a multiple of 8, and the jump.

- An import's jump is 12 bytes: `adrp x16, got`, `ldr x16, [x16, got]`, and `br x16`. The first two have the relocations `R_AARCH64_ADR_GOT_PAGE`, 311, and `R_AARCH64_LD64_GOT_LO12_NC`, 312, against the function's symbol. Through the global offset table the jump reaches any address, as the x86-64 one does.
- An export's jump is 24 bytes, the same four instructions and distance word as in the first code, which the join fills in.

`Image::stubs` gives each foreign function a stub in our program, which is `adrp` and `add` of the load address, a subtraction of the distance and `br x16`. It uses only `x16` and `x17`, so the arguments and `x8` reach the function. `Image::join` aims the distance words, and `Image::new` takes the image if `e_machine` is 183.

## The calls that come in

C's calls to Rattle go through the first part of an adapter and `_enter`, as `adapters` says. `_enter` saves `x19` to `x28` and `x29`, `x30` in a frame of 160 bytes, finds the thread's record under a pthread key, and sets `x28` and `x27` from it. It calls the second part with `x6` at the saved registers, and keeps C's result registers, `x0`, `x1` and `d0` to `d3`, while it returns. A call on a stack that the record doesn't name borrows another, as on x86-64.

The routines that libc calls keep the registers that C's functions keep. They don't save `d8` to `d15`, since the assembler has no names for them and Rattle's code never writes them. A word that a routine returns to Rattle is in `x9`, and to libc in `x0`. libc's own functions give a word in `x0`.

## What it needs from the runtime

From `runtime`, over `a64_assembler::Assembler`: `RuntimeConfig`, `set_up_library`, `load_stack_size`, `find_region_size`, `find_stack_end`, `enter_region`, `find_thread_pointer` and `map_stack`. Their registers are x86-64's, as `PORT.md` maps them:

- `load_stack_size(register)` changes only `register`.
- `find_region_size` takes the stack's size in `x1` and gives the region's there. It changes `x3` and `x9`.
- `find_stack_end(region)` takes the region's size in `x1` and gives the end of the stack there, page-aligned. It changes `x3` and `x9`.
- `enter_region` takes the region in `x19` and the stack's end in `x1`. It sets `sp`, `x27`, `x29` to 0 and `x28`, and changes `x9`, `x3` and `x2`.
- `find_thread_pointer` takes the page for the locals in `x1` and gives `x28`. It changes `x9`, `x3` and `x2`.
- `map_stack` takes the length in `x1`, and gives the address or a negative error in `x9`.
- `set_up_library` may change any register but `sp`, so the frame saves them.
- All keep `x19` to `x21`, but `set_up_library`.

And the routines `Runtime::MapPages` (the size in `x0`, an address in `x9`, 0 if it fails), `Runtime::UnmapPages` (the start in `x0`, the size in `x1`; it changes `x0` to `x2`, `x8` and `x10`), `Runtime::Copy`, `Overflow`, `Panic`, `Start` and `Spawn`, and the system call `exit_group`, which `hosted` replaces with libc's `exit`. `start_hosted` needs `x19` and `x2`, as the first code leaves them.

## How it is checked

- `bazel build //compiler/backend/aarch64/hosted:hosted` compiles it, and the crates below it.
- A Python copy of the writer in `table.rt` made an object that `readelf` reads as AArch64 with the two relocations of each import. GNU `ld` linked it with a C program, and the table's disassembly was as above. With the distance word and a global patched, `main` jumped into the program, and the import jump to `exit` ran: the exit status was 42.
- `bazel test //tests/ffi/...` passes natively: 73 tests, which join real images and run the table, the routines, `_enter`, threads, signals, libraries and callbacks on other stacks.

## Open

- The x86-64 crate's `tests/` isn't ported. It only tests which shared objects the join refuses.
- `cli/src/messages.rt` still says that an image is for x86-64.
