# A written Mach-O file and its modeled launch

[MachOWrite.antt](../src/MachOWrite.antt) writes a Mach-O file from the body of a linked file, for
the layout that our link makes. `loads`: the loader model of [MachO.antt](../src/MachO.antt) takes
it. `words_kept`: at every slide, the code segment holds the body's bytes at their linked
addresses. `write` checks the three facts that a build does not say (the slide on a 16 KiB page,
the entry on a word, the entry inside the code) and names the one that fails. Linked programs have
these alignments today, since their headers ask for 64 KiB.
[MachOSupported.antt](../src/MachOSupported.antt): every written file below 4 GiB is one that
[NativeSupported.antt](../src/NativeSupported.antt) supports.

[MacLaunched.antt](../src/MacLaunched.antt) is the launch of a process of one thread: the file, the
slide, the mapped code, `pc`, `sp` and the stack, each a named premise. `valid_launch` meets all of
them for a two-word program, and `rejected_image`, the same file with writable code, fails at
`loads`. `MacLaunch` of the thread machine
(`rattle/compiler/backend/aarch64/proofs/refinement/macrun`) is the launch of the process that runs
the linked words. This record is the launch of a Mach-O file in the loader model. They are two
records, and neither is derived from the other.

`Joint.antt` of `rattle/compiler/backend/aarch64/proofs/refinement/macho_witness` holds them
together. For every accepted image it gives one process of the model's `execve` that meets
`MacLaunch`, and if `write` accepts that process's address, the written file is launched at the same
address with the same stack pointer and the linked words. It gives addresses that imports can be
bound to, distinct and outside the image and the stack. Its test, in the Linux build:

```
bazel test --define=a64_logic=on --define=a64_assembler=on \
    //compiler/backend/aarch64/proofs/refinement/macho_witness:macho_witness_test
```

On an Apple Silicon Mac, with an installed kit:

```
bash arm64-evidence/wc/launched/check-kit.sh PREFIX
```

It checks the writer, its bytes and the supported set, and needs two false versions refused: a
writable code segment that loads, and a writer without one of its checks. It does not check
MacLaunched.antt, which needs the processor's model.

Limits. These are definitions and theorems about a model, not a launch that macOS was seen to make.
macOS makes a segment with the flag 0x10, as `__DATA_CONST`, read-only once the loader has written
it, and this model keeps the rights of the file. Nothing is claimed of signing: `signed` is a
parameter. The written file has no import tables, no `__PAGEZERO` and no signature, and neither
`macos/link.sh` nor Apple's linker is proved to write it.
