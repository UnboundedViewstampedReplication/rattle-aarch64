# A launch, as the program and dyld report it

`python3 -B launch.py PREFIX` builds the small program of [probe.s](probe.s) and
[probe.c](probe.c), runs it, and compares what it found of its own launch with dyld's
`DYLD_PRINT_SEGMENTS` and `DYLD_PRINT_BINDINGS` and with the loader model. PREFIX is an installed
kit, whose elaborator checks the comparison with the model.

**This is observed by the program itself, not from outside.** Its first instructions, at the entry
that `LC_MAIN` names, save the registers. What dyld ran before them is not seen, and no debugger
was used.

| Observed | Compared with | Result on macOS 27.3, Apple Silicon |
| --- | --- | --- |
| The address of the first instruction, and the slide | `MachO.entry_of` on the model's plan of this file; whole 16 KiB pages; dyld's slide | agrees |
| The protection of each segment | the plan's rights | agrees, with one point the model does not have: `__DATA_CONST` has the flag 0x10 and is read-only once dyld has written it, while the model keeps the header's read and write |
| The bytes of `__TEXT` and `__LINKEDIT` | the file's bytes, as `MachO.contents` says of what cannot be written | equal |
| Where each imported pointer points | the slots and names that `NativeLayout.read_binds` reads from the two tables; dyld's list of names | agrees: 12 pointers |
| `x0` to `x3`, `sp` and the stack | what C's `main` gets: the count, then `argv`, `envp` and `apple` one after another, `sp` a multiple of 16, a stack that can be written and not executed | agrees. The loader model says nothing of registers or the stack |

The program is bound at launch (`DYLD_BIND_AT_LAUNCH`) and linked with `-no_fixup_chains`, since
the model reads the older binding tables, which `rattle-native` writes too. It is linked by
Apple's linker and is not a Rattle program.

`launch.py PREFIX --wrong` expects the entry four bytes further on, and the theorem `entry` is
refused.
