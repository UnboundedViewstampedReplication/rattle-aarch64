# `codegen/optimizing/emission/theory` for AArch64

`Enter` and `Leave` make the frame, sp stays where it is between them, and the return address is in `x30`
(`aarch64/o3/emit/README.md`).

| File | What differs from x86-64's | Why |
|---|---|---|
| `specs/Rewritten.antt` | the lines are the stack check at the entry, then each item spelled alone: calls, tail calls and addresses change, a release store is `Item.StoreRelease`. No stances, shifting, rebasing, red zone or late check. `checks_calls`: a function that calls something that comes back has checked | emit's rewrite does nothing else |
| `specs/Internal/Setup.antt` | body sp is the entry sp less the frame's size; `Stands` is a state shown at an item, with x30 the caller's where the frame keeps none | a function without a frame has no word for the return address |
| `specs/Internal/Tracks.antt` | a call pushes nothing; the word at the entry sp less 8 holds the caller's x30 only where the frame keeps it | the same |
| `specs/Internal/Measure.antt` | `At.call` has one premise less | layout emits no `vzeroupper` |
| `lemmas/Calls.antt`, `lemmas/Calls/{InLine,Stopping,Handing,Clobbering}` | calls push nothing and keep the return address in x30; an item spells only the transfer | emit's rewrite on arm64 |
| `lemmas/Calls/Atomics.antt`, `lemmas/Calls/InLine/{Syncing,Rows,Acting}` | an atomic step is one `Sync` line with `ldar`/exclusives behind it; no flow section | arm64 has no `Flows` |
| `lemmas/Calls/InLine/Releasing.antt`, `lemmas/Calls/Special.antt` | a release store is `Item.StoreRelease`, its access from `Releases`; `special_does` takes no release argument | `stlr` is the access |

Copied: `specs/Internal/Holds.antt` (the processor's type is the scene's; `IsBack` stands where x86-64 has
`ShownAt`, with the link register), `lemmas/Weight.antt`.

Not here: `specs/Stances.antt` (sp does not move in a body, so nothing has a stance).

Not needed: `codegen/optimizing/x86/theory/assemble`, since its `Written` spells items in x86-64's bytes.

New: `lemmas/Starting.antt`. `Setup.entry_core` and `entry` are fields where x86-64 computes the core from the
state; `every_start_has_a_core` supplies them for any state whose bytes are below 256 and whose sp is a multiple
of 16.

`lemmas/Checking.antt`: the check is three lines before the first item; x86-64's late check, aligned frame and
`Checking/Receiving` have no counterpart. `lemmas/Opening.antt`: the prologue is `Enter` or nothing.
`lemmas/Leaving.antt`: a return and a tail call share `Frees`, so no stance and no clearing. There is no
`lemmas/Standing.antt`: sp does not move in a body.

## Who supplies `Room`

`limit` is `setting.stack.start + 4112` (`reserved_stack`), which `IsCalled.has_limit` puts in `r15`. A function
that does not check has a frame of at most 3072 bytes (`may_skip`).

| Field | Supplied by |
|---|---|
| `entered` | the caller: `IsAtEntry` of the frame |
| `sane` | the caller: `IsSane` of the bytes, a premise of the lowered function |
| `is_aligned` | the caller: `IsCalled.is_aligned`, sp % 16 ≡ 0 |
| `is_above_limit` | the check at the entry: it goes on only if `sp - size ≥ r15`, so `body_rsp ≥ limit` |
| `is_deep`, checked | `is_above_limit`, and 4112 ≥ 16 |
| `is_deep`, unchecked | `IsCalled.is_above_limit` (`r15 ≤ sp`): `body_rsp ≥ limit - 3072 = start + 1040 ≥ start + 16` |
| `has_size` | `size ≤ entry sp`, which either case above gives, so the subtraction does not stop at 0 |

The check is a signed comparison: if `sp - size` wraps, it is negative and the function aborts.

## The end

`lemmas/Uppers.antt` and `lemmas/Lines.antt` carry what is known of RDX through the ordinary lines; `Stands`
states it. `lemmas/Simulation.antt` takes the rules for calls as arguments, and `lemmas/Theorem.antt`
gives them: `lemmas/Calls.antt` has `any_call` and `any_tail`, `lemmas/Calls/Rules.antt` the rest. The rank that
`AnyAimed` asks of the rest is one less, since the load aimed at takes a step of its own.

`specs/Assembled.antt` has, where x86-64 has `relocated : Relocated lines constants code`, the addresses, what
is known at each line, and `Behaves` of loaded code, as fields. `bytes` owes them.

`lemmas/Theorem.antt` states x86-64's `IsEmitted`. `Setup` can be built only of a state whose bytes are below
256, whose sp is a multiple of 16 and which stands at the first line, so the invariant carries the three: sanity
gives the first and `IsAtEntry` the others. x86-64 needs none, since it computes its core from any state.
