# The order of memory, AArch64 against store buffers

All of it is over abstract memory events (`specs/Suffices.antt`). The model of Linux keeps total store
order as part of its processor. No theorem about a file uses what is here, so each still assumes that order.

`bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/apart:apart_test //compiler/backend/aarch64/proofs/served:served_test`

## Proved

| Name | File | Says |
|---|---|---|
| `ScheduleRuns` | `Scheduled.antt` | a schedule of an allowed execution is a run of the machine |
| Ordered | `Ordered.antt` | a schedule exists when each two events of a thread are ordered by a step of Arm's `ob` |
| Mutex | `Mutex.antt` | in each run of the machine, the thread that takes the lock reads the data written (instruction words) |
| `Linearises` | `Linear.antt` | `ob` of an allowed execution has a total order |
| `OneThreadSuffices` | `OneThreadProof.antt` | with one thread, each execution that Arm allows is a run of the machine with the same loads and final memory, over abstract loads, stores, swaps and barriers; no machine code |
| `OnlyThreadRuns` | `OneThreadProof.antt` | a program that gives no other thread an instruction has one-thread executions |
| `strong_runs` | `Strong.antt` | any number of threads, each load an acquire and each store a release (or a swap or barrier): each execution that Arm allows is a run of the machine with the same loads and final memory. Example: `handed_runs`, two threads |
| `strong_cell_runs` | `Strong.antt`, `Cells.antt` | the same over cells that each hold a number in some bytes of memory that no other cell has |
| `no_common_byte`, `holds_one` | `Words.antt` | cells that are aligned words of 1, 2, 4 or 8 bytes, low byte first, where a word that is stored to overlaps no other: an access to another cell touches none of its bytes, and a cell's bytes spell one value. Example: `handed_runs_on_words`, two 8-byte cells |
| `separated`, `both_load` | `Overlaps.antt` | from the source's rule that two threads' accesses at different addresses or widths overlap only if both load: no premise that atomics have one width. `both_run`: an 8-byte and a 4-byte load of the same bytes. `conflicting_write_refused`: a store under a wider load does not keep the rule |
| `not_older` | `Published.antt` | a flag stored with a release and loaded with an acquire that reads it: the loader's later load of the data is not older than the writer's earlier write, plain accesses included. `unordered_is_false`: without the acquire it fails, on `Counter.antt`'s execution |
| `reads_the_word` | `Published.antt` | after the same flag, a load of a byte that only the earlier write stored gets its value: a block handed over by an allocator, a table filled before it was published. `unordered_is_false` is what fails without the publication order. Example with every premise met: `passed_reads`, four events |
| `runs_nothing`, `starts_from` | `Launch.antt` | a thread created while the program runs, as a release store of a request and the new thread's acquire load of it: one that reads zero has no further event, and one that sees the request reads what was written before it. `prompt_starts`: a successful start. `late_allowed`: with the start word written after the request, Arm lets the new thread read it unwritten. That thread creation by the kernel orders memory this way is assumed |
| `reads_zero` | `Closed.antt` | a page closed and granted again: no load of it reads an old value, plain loads included, whatever closing left in it. Assumed of the mapping: a grant behaves as a store of zero to each byte after every earlier store, a closed page faults with no event, and the address is passed on by release and acquire. Example: `again_zero`, five events |
| `start_held`, `map_held`, `start_needs_first`, `unmap_needs_before`, `unmap_needs_after`, `map_needs_before`, `map_needs_after` | `Barriers.antt` | over the words of the Mac runtime around `pthread_create`, `munmap` and `mmap` (`RuntimeWords.antt`): with the `dmb ish` words, another thread that sees a later store sees the earlier one; with any one of the five taken out, Arm allows that it reads 0 there |
| `second_needs`, `first_inherits`, `old_rule_borrows` | `PairStore.antt` | after a load into x1 and `stp x1, x3`, a reload of the second slot (offset 8) gives the next access no dependency on that load, and a reload of offset 0 does. Byte `k` of the 16 takes the dependencies of the first register if `k < 8`, of the second if not; the model's run of the words shows x1 at offset 0 and x3 at offset 8. `old_rule_borrows`: one dependency for the pair makes offset 8 rest on the load too. Only these four instructions: no general rule for a program with a pair store is here |
| `OneThreadServed` | [`../served/specs/Served.antt`](../served/specs/Served.antt) | for one thread, the memory that the model of Linux runs on has a run with the same loads and final bytes as each execution that Arm allows. It does not speak of accesses wider than a byte, of the instructions of a file, or of the steps of the model of Linux |
| `handed_down`, `no_circle`, `no_cycle_of_starts` | `Generations.antt` | root, child, grandchild, the child touching no memory. A word the root stored before its start is not older for the grandchild's load; no load of the root before its start reads what the grandchild stored; two threads don't start one another. Assumed of macOS: `Kept` with the start edges, among them that a start comes after the start of the thread that makes it. `fresh_kept`, `fresh_allowed`: the premises hold together. `direct_only_keeps`, `stale_load`, `stale_allowed`: with the order over direct children only, Arm allows that the grandchild reads the old word; `generations_refuse_it`: the premise refuses it. Events only: no instructions of a file, no kernel |
| `then_`, `no_loop`, `premise_forbids`, `loop_allowed` | `Dependency.antt` | a store after a load of the same thread that decided a branch, an address or a size, with a mapping call between: it is ordered after the load by a `dmb ish` between them, or by a premise that it keeps the dependency through the call. Then no thread that reads the store with an acquire and stores again gives the load its value. With neither, Arm allows that cycle (`loop_allowed`, the barrier skipped). Events only: no instructions of a file |

## The barrier schedules

The words, from the barrier before each call to the barrier after it or to the call:

- `pthread_create`: `dmb ish`, `adrp`, `add`, `add`, `add`, `mov`, `bl`
- `munmap`: `dmb ish`, `bl`, `dmb ish`
- `mmap`: `dmb ish`, `bl`, `dmb ish`

`RuntimeWords.antt` has each of the 7 calls word for word, and
`python3 -B macos/observe/run.py schedules --kit PREFIX` compares it with a linked program (it
ignores where each `bl` goes). The schedules use the first call of each name. A schedule is the
thread's own store, those words, its own store: a `dmb ish` is a barrier, a `bl` is one store that
stands for what the call does to memory, and the other words make no event. The other thread's two
loads are not runtime words.

Met by the words: the order between the stores, which is what `Closed.antt` asks of a store of
before (`Before`) and what a start word needs under the start's request. Assumed of the kernel's
calls, as before: that a start, a new mapping and an unmapping act on memory as such a store, and
that the other thread's first load acquires. The schedules are hand-made executions, one per
missing barrier, not every execution of the words, and no `Follows` ties them to a program.

## What the mapping call is assumed to do

In `Dependency.antt`, of the system and not proved: the call is one store that stands for what it does
to memory; a later store of the thread keeps the dependency of a load that decided whether the call is
made, its address or its size (Arm's rules don't see the kernel's instructions), unless a `dmb ish`
holds it; and a new page reads zero as if each byte had been stored after every earlier store
(`Closed.antt`), of which these theorems use nothing: loads of the new page are not covered.

## What `strong_runs` assumes

A turn is one step of the store-buffer machine: one thread's next instruction, or one store of its
buffer reaching memory. Addresses are fixed. A cell is a byte (`strong_runs`) or a word (`strong_cell_runs` over `Words.antt`);
each is accessed whole. Loads of the same bytes at other widths are covered where no thread stores to
them (`Overlaps.antt`). One thread's own overlap of its stores at another width is excluded by a premise
(`own_width`), though the source allows it.
Over words, the caller gives a byte memory that spells the first values.
The number of threads is given by the program, and there is no kernel; `Launch.antt` models a start
by memory events only. A thread that halts makes no more events. The execution is `IsAllowed`, the part of Arm's
model written in `Suffices.antt`. A plain access (`ldr`, `str`) is refused even where it cannot
race. It does not speak of the instructions of a file: the programs are written out.

`not_older` is over `IsAllowed` executions with fixed addresses and byte cells. It assumes the load
of the flag read that store. It says nothing of a thread's exit or a library's join, of whether the
flag is ever seen, or of the instructions of a file.

## Refuted

Three forms of the general statement (no clash on the machine gives a run for each execution), where
the program claimed what its stores depend on. `Counter.antt` disproves the first. The other two were
broken by hand-checked programs, not in the checker, and are not in these files.

## Open

- `WrittenSuffices` (`Derived.antt`): the general statement with the dependencies computed from the
  instructions. A random search found no counterexample. That is not a proof.
- The link to the model of Linux: that whatever an Arm processor does with a one-thread file, the model
  can do too. `OneThreadServed` is about its memory and one-byte accesses; no statement of the rest is here.

## What the one-thread theorem leaves out

- What the kernel writes for `read(2)` must be among the thread's own stores, in program order.
- No page that another writer fills (the vDSO's data) may be read.

## The model

A load is `strong` only if it is a real acquire (`ldar`, or the read of an atomic instruction).
`ldr` with `dmb ish` is a weak load and then `barrier`. Arm's rules that are left out only add order,
so a statement over `IsAllowed` covers more executions than the processor shows.
