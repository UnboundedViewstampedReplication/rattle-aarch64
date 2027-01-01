# What differs from `codegen/quick/machine`'s text

`Live.antt` is x86-64's, as it is.

| File | What differs |
|---|---|
| `specs/Allocated.antt` | `IsLaidOut.is_aligned` asks that a frame's size is a multiple of 16. `emit/frame.rt` saves registers in pairs of 16 bytes and no return address is on the stack, so the saved registers do not change the alignment. With no saved register, `area_is_below` asks that the area ends inside the frame, since no word lies above it: `emit/frame.rt` pads such a frame. |
| `specs/Lines.antt` | A line keeps x86-64's effect and the chip runs virtual instructions for it (`o3_bytes`' `From`, `FromWith`, `Syncs`), so `Behaves` carries what is known of the flags, and there is no `IsEncoded` host. `Ret` and calls go through the link register. `calls_register` is new, `calls_through` leaves the code in `rax`, and `pushes_pair`/`pops_pair` are `stp` and `ldp` of two saved registers. `releases` is `stlr`, with `o3_bytes`' `Releases`. An atomic line has its effect only where its operand is cleared above the word (`exec_cleared`). Vector spreads are `⊥`. Addresses are below `2 ^ 48`. `returns`: after a call nothing is known of the flags. |
| `specs/Internal/Spelling.antt` | A spelling is virtual instructions, not bytes. A pair's push and pop are `PushPair` and `PopPair`. |
| `specs/Internal/Selected.antt` | The prologue saves registers in pairs of 16 bytes, the kept ones and then `x30` (`saved_slots`, `paired`), and tail calls restore them before the jump. `Makes` is here, as `o3_bytes` declares it inside its chip; it covers a release store, whose line `Syncs` names (`IsAccessLine`). `==` and `!=` of floats jump on `Ne` of the answer (`jumps_on`, `turns_on`). |
| `specs/Internal/Shows.antt` | `depth` is what `emit/frame.rt` leaves between `rsp` and the caller's `rsp`: the frame and 16 bytes for each pair of saved registers, `x30` among them if `Setup.links`. No return address is above it, so an incoming word is at `depth + 8 * (key - 32)`. User space ends at `2 ^ 48`, without x86-64's free page below it, so the incoming words may end at `2 ^ 48` (`Sees.is_low` uses `≤`). `IsAtHome.above` asks that a float's word says nothing above its low 8 bytes, and there is no `IsAbove`: a home of a float keeps 8 bytes, as `emit/vectors.rt` moves them, and every operation that makes or reads an upper half is declined. `Setup.calls_save_link`: a call that comes back with lines after it has `x30` saved. |
| `lemmas/Slots.antt` | New: the pairs of each set of saved registers, as `emit/frame.rt` pushes and pops them. |

The frame is that of `aarch64/quick`'s `emit/frame.rt`.
| `specs/Internal/Selected.antt`, the tables of jumps | The lines are those that `quick/encode` writes: `adr`, `add` with the number shifted by 2, and `br` (`through`, a line that x86-64 lacks). The first register holds the number of the entry, not its distance, and an entry is one word. |
