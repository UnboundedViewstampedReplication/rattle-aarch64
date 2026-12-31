# The Mac theorem

    bazel test --define=a64_logic=on --define=a64_assembler=on \
        //compiler/backend/aarch64/proofs/refinement/macrun_theorem:macrun_theorem_test

`specs/Exists.antt` shows that the premise about the launch is not empty. For an accepted image there is a
process of the model's `execve` that meets `MacLaunch` (`mac_launch_exists`), and its host and launch meet `IsHost`
for a source without AVX-512 (`host_is`). This is no launch that macOS was seen to make.

One premise is left beside the accepted build: the source takes no AVX-512 (`host_is`). Every arm64 build meets it,
since the command line refuses that processor for any target but x86-64.

`specs/Witness.antt` applies both to what a driver builds (`mac_witness_built`): for the file of an accepted O3 build,
one host, launch and process meet every premise about the launch. A witness is not an observed launch by macOS. A
placement under 4096 or past 2^47 has no `MacLaunch` (`specs/Launch.antt`).

`mac_witness_named` gives one such launch part by part: the objects and the linked ELF file they make, the
launch, the host, the process, its slide, the stack's range and the memory at entry, and that they meet
`MacLaunch` together. An overlapping placement can't: `no_stack_in_image` refutes a `MacLaunch` whose stack
reaches a byte of one of the image's segments. Three things that a Mac process also has are no part of
`MacLaunch`, so neither theorem says anything of them: the Mach-O file and its writer, the addresses that
its imports are bound to, and the stubs. The stubs belong to the one `svc` step, a premise below.

## Outside the theorem

- The writer of the Mac file. The theorem is about the linked ELF file. `macos/link.sh`, with `macos.rt` and
  Apple's assembler and linker (or `macos/macho.py`), makes the Mach-O from the program's assembly, and no
  theorem covers any of them. That the Mach-O has the linked words is a premise here. For a file that
  the writer in `../../../macos/writer` returns, `IsMacFile` says it, under our model of the loader
  (`arm64-evidence/wc/launched`). This theorem doesn't use that yet.
- Tables, statics and foreign code. The theorem adds no premise about them to the accepted build's own, and it
  widens none: it is for builds with no added copies of functions in their tables (`no_copies`), statics as the
  program declares them, and foreign code only where the proof has a meaning for it and it makes no system
  call. The shim and `gate.s` are not the program's foreign code: they are the premise of the `svc` step, and
  nothing is proved of their words.
- dyld loads the shim and `libSystem` and runs their initialisers before `main`. Assumed: nothing that they do
  changes the image's words, its data or the stack that the shim makes for it.
- The operating system (XNU and `libSystem`) changes no memory and no register of the program between its own
  steps, but for `x18`. Its calls do what the premises of the calls say.
- The CPU runs each word as the A64 model decodes it, and shows no more on its weaker memory than the model's
  store buffers.
- Startup. `main` of the shim lays out the stack and `rat_enter` jumps to the start routine. Nothing is proved
  of them: what they leave is what `MacLaunch` asks.
