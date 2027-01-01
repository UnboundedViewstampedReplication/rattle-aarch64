# What differs from x86-64's quick emission

- Not here: `lemmas/Encoding`, `lemmas/Forms` and `lemmas/Spreading`. They prove that the bytes x86-64 writes do what
  the lines say on the x86-64 chip.

| File | What differs |
|---|---|
| `specs/Internal.antt` | The chip and its registers are `X86.chip`'s. `Call.entry_core` is a field, shown by `entry_shown`, as O3's `Setup` has it. The return address is `x30`: `has_return_address` is about the slot that the prologue stores it in, and `IsAtLine.keeps_link` about the register where it stores none. Saved registers are in pairs of 16 bytes. |
| `lemmas/Processor.antt` | The chip is `X86.chip`'s: `ShownAt` and `HasEffect` take what is known of the flags, and `Leads` the link register too. No `push` for a call. `sent` reads a stack word at sp. Writing needs the right to read. |
| `lemmas/Lines.antt` | A line that always runs goes on: a `ret` and the link's store and load are not such lines. `Leads` is at a line's known flags, weakened into the next by `falls`. No vector spreads. |
| `lemmas/Labels.antt` | A label carries what is known of the flags into the line after it. `leads_by_jump` takes the label's low address and the weakening at the destination. |
| `lemmas/Straight.antt` | Lines stated at their known flags and the link register. A spread never runs. |
| `lemmas/Keys.antt` | No return address: the first stack word lies at sp. |
| `lemmas/Moves.antt` | A float home holds 8 bytes, so what a float's word has above them is always unknown. |
| `lemmas/Seeing.antt` | The chip is A64's. The frame's top is the entry sp, the area of a leaf without one is below the body, and registers are saved in pairs with x30. |
| `lemmas/Onward.antt` | The chip is A64's. What is shown keeps the link register. |
| `lemmas/Simple.antt` | The link register is carried over the lines. |
| `lemmas/Jumps.antt` | The link register is carried to every label. The known flags are weakened past a `here` line and into a label. A branch gives the state its destination asks of the flags. |
| `lemmas/Turns.antt` | A copy of a loop carries the link register, and a branch back gives the state its destination asks of the flags. |
| `lemmas/Calls/Sending.antt` | What is left is told the chip's link register where the prologue saved none. |
| `lemmas/Calls/Leaving.antt` | Registers come back by pairs; the return is to `x30`. |
| `lemmas/Opening.antt` | The registers are saved in pairs with `x30` by `stp`, and no return address is pushed. |
| `lemmas/Accesses.antt`, `lemmas/Accesses/Atomics.antt` | Between an atomic's lines is proved over the virtual chip. |
| `lemmas/Theorem.antt` | The invariant carries what `Call` takes of the chip at entry. |
