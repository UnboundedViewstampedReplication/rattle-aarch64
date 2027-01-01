# Files that stand over rattle/bootstrap/proof

| File | Why |
|---|---|
| `src/Runtime/Drafts.antt` | the native a64 assembler's words: jumps with a skipping word, references, `failed` |
| `src/Runtime.antt` | a fragment that only contains bytes also needs their alignment |
| `src/Host.antt` | `code_at_word`: a routine's address is a word's |
| `src/Control/Routines/Calling.antt` | a call leaves its return address in `x30` and writes no memory; a `Shows` is read through `core`, `wide` 0, and the caller keeps `sp` aligned |
| `src/Machine/X64/Steps.antt` | accesses of the virtual instructions; user addresses are below `2 ^ 48`, with no spare page |
| `src/Machine/X64/Parts.antt` | the same bound |
| `src/Machine/Commands/Steps.antt` | the bytes a command touches end at most at `2 ^ 48`; a loaded register is not `rsp` |
| `src/Machine/Commands/Streams.antt` | the same bound |
| `src/Machine/Commands/Registers.antt` | a virtual `mov` into `rsp` asks alignment, so the register moved into is not `rsp` |
| `src/Control/Returning.antt` | a `Shows` is read through the native registers; `HasGone` also sets `wide` to 0, which the result does not read |
| `src/Control/Floats/Steps.antt` | no float operator or conversion is compiled |
| `src/Machine/Placed.antt` | pieces are whole words, so code after them is a code address |
| `src/Machine/Encoder.antt` | virtual's `encode`, not x86's byte encoder |
| `src/Machine/X64/Operators.antt` | virtual's divide condition and flags |
| `src/Machine/X64/Operands.antt` | a variable register is not `rsp` (premise `not_rsp`, given at each call) |
| `src/Machine/X64/Runs.antt` | the same premise |
| `src/Machine/X64/Theorem.antt` | the same premise |
| `src/Activation/Changes.antt` | the stack ends below 2 ^ 48, not 2 ^ 47; the frame is inside it, so nothing is asked of the mapping |
| `src/Machine/Scene.antt` | `Fits` bounds the frame and the statics by 2 ^ 48, as arm64 does |
| `src/Theorem.antt`, `src/Theorem/Backed.antt` | arm64's runtime theorem: native core, plain calls (premise `MakesPlainCalls`) |
| `src/Abi.antt` | copies of codegen's two lemmas, so codegen needn't be mounted |
| `src/Cat.antt` | cat's last sentence (new) |
| `src/Link.antt`, `src/Link/Program.antt`, `src/Link/Sections.antt`, `src/Link/Slots.antt` | arm64's `CanLink`, `CanWrite`, `HasProgram` fields and the gaps between segments |
| `src/Data/Chunks.antt` | `fills` names `unfolding stored` (the a64 memory's) |
| `src/Data/Loaded.antt` | addresses are below `2 ^ 48`; `constant_is_in_image` and `address_is_low`, which the arm64 runtime theory doesn't have |
| `src/Link/Items.antt` | a pointer entry is `R_AARCH64_RELATIVE` (1027) |
| `src/Control/Entering/Start.antt` | the prologue checks 16 bytes under the frame, not 8 |
| `src/Control/Arguments/Calling.antt` | a call writes no `Rsp`: the return address goes to the link register |
| `src/Control/Entering/Referring.antt` | user addresses end below `2 ^ 48` |
| `src/Control/Running.antt` | user addresses end below `2 ^ 48` |
| `src/Control/Storage.antt` | user addresses end below `2 ^ 48` |
| `src/Operands/Callees.antt` | user addresses end below `2 ^ 48` |
| `src/Simple/Tables.antt` | user addresses end below `2 ^ 48` |
| `src/Simple/Aggregates.antt`, `src/Control/Entering.antt` | the same bound |
| `src/Control/Statements.antt` | a jump through a register needs a word-aligned target: `run_go_to` takes the routine |
| `src/Control/Atomics/Locked.antt` | the old value arrives zero-extended; a word ends at `2 ^ 48` at most, as arm64 rights ask |
| `src/Control/Passing.antt` | a written register is not `rsp`: `put_runs` and `puts_word` take `is_rsp r ≡ false`, which each caller gives by `refl` or `word_not_rsp` |
| `src/Control/Arguments/Filling.antt`, `src/Control/Routines/Words.antt`, `src/Control/Floats.antt`, `src/Control/Atomics.antt` | the same premise; in `Atomics` a word ends at `2 ^ 48` at most |
| `src/Sound.antt` | the linked code is sound (new), from `CanLink`; `x64_linking`'s `Lemmas/Facts.antt` can't load here, so its list lemmas are copied |
| `src/Link/Claim.antt` | `has_room`: an item starts at a multiple of 16 and ends a slot before the image's end |
| `src/Index.antt` | one premise more, `MakesPlainCalls` (arm64's theorem asks it) |
| `src/Mounted.antt` | the virtual crate has no `Lemmas.Stubs` |
| `src/FramesValid.antt` | new: `emit EnterFrame` and `emit LeaveFrame` are valid code, by computing |
