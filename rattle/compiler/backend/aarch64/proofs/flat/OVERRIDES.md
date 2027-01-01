# What differs from `codegen/quick`'s text

| File | What differs |
|---|---|
| `specs/Placed.antt` | The frame's size is `emit/frame.rt`'s: a multiple of 16, with a spare word when no register is kept. |
| `lemmas/Writing/Allocating/Placed.antt` | Proves arm64's `IsLaidOut`: `area_is_below`, and a size that is a multiple of 16. |
| `lemmas/Writing/Allocating/Kept.antt` | Has its own `swept_count`, so the allocator does not rest on `Writing/Choosing`. |
| `lemmas/Tables/Opening.antt` | Takes `get_elem?-append` from `Tables/Knowing`, since arm64's `o3_bytes` has no `Lemmas.Lists`. |
| `lemmas/Tables/Building.antt` | As `Tables/Opening`. |
| `lemmas/Readers/Calls/Arriving.antt` | Addresses are below `2 ^ 48`. |
| `lemmas/Tables/Binding.antt` | As `Tables/Opening`. |
| `lemmas/Tables/Entries.antt` | As `Tables/Opening`. |
| `lemmas/Readers/Calls/Taking.antt` | Addresses are below `2 ^ 48`. |
| `lemmas/Readers/Lowering/Memory.antt` | Addresses are below `2 ^ 48`. |
| `lemmas/Readers/Lowering/Aggregates/Placing.antt` | Addresses are below `2 ^ 48`. |
| `specs/Written.antt` | A line is spelled by virtual instructions, a reference or the encoder's jumps: items, not bytes. |
| `specs/Internal/Writing/Bytes.antt` | `Puts` and `Refers` over items. x86-64's byte layout is gone. |
| `specs/Internal/Writing/{Finished, Ordered, Outlined, Routed}.antt` | What `a64_encode` says of its own tables. |
| `specs/Internal/Writing/{Accessing, Effects, Forms, Heads, Moving}.antt` | `a64_encode`'s types; `Makes` of any chip; `Tests` of the branch's condition. |
| `specs/Internal/Writing/Emitting.antt` | Items, not bytes. The prologue saves `x30` if the function makes a call. |
| `specs/Internal/Mir/Listing.antt` | `IsList`: the list ends at or below `2 ^ 48`, not under `2 ^ 47`. |
| `specs/Internal/Writing/Effects.antt`, `lemmas/Writing/{Choosing/Reloading, Choosing/Writes, Effects/Floats, Effects/Loads, Lines/Performing, Words/Offered}.antt` | Symbols sit below `2 ^ 48`, not `2 ^ 47`: user space ends at `2 ^ 48`, as `Listing`'s `IsList` says. |
| `specs/Internal/Writing/Tables.antt` | `Clamps`, `Indexes`: `5 *` removed; arm64 leaves the entry number and scales in the table (`lsl #2`), so Picks wants the entry number. |
| `lemmas/Writing/Words/Indexing.antt` | arm64 picks the entry unscaled. |
| `lemmas/Tables.antt` | Lists `Tables/Entering`, which only arm64 has. |
| `lemmas/Writing/Words.antt` | Names `Emitted`, arm64's lemmas from the encoder's instructions to written lines. |
| `lemmas/Writing/Lines.antt` | Names `Calls` and `Framing`, arm64's lines of the calls and the symbol jump. |
| `specs/Internal/Writing/Vectors.antt` | `Reloads` and `AssignsWhole` speak of the low 8 bytes: no value is held whole on arm64. |
| `lemmas/Writing/Choosing/Values.antt` | `is_put_whole`, `calculates_whole`, `calculates_whole_with` and `loads_whole` are out. They had no callers, and put 16 known bytes at home, which `Shows.above` (`IsNarrow`) cannot say. |
| `proofs/Invariants/Emit/Frame.antt` | arm64 saves registers in pairs, in loops that x86-64 has not. |
