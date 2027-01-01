# Files that stand over rattle/bootstrap/backend

| File | Why |
|---|---|
| `src/Code.antt` | no `*Wide` instructions; bytes only from the spec (`by_spec`, which refuses what has no lowering or word); jumps are 4 and 8 bytes; `fits` takes `EnterFrame` and `LeaveFrame`; a piece is whole words, and pieces merge only then (alignment) |
| `src/Statements/Floats.antt` | no float operator or conversion is compiled |
| `src/Statements/Calls.antt` | a call links through x30; `EnterFrame`/`LeaveFrame` make x86-64's frame; the lengths of the jumps |
| `src/Linker/Slots.antt`, `src/Linker.antt` | pointer entries are `R_AARCH64_RELATIVE` (1027, not 8); `is_whole` keeps the text within a `bl` (`hints.sizes.text < 2 ^ 26`) |
