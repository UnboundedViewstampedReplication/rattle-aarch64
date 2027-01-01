# The theorem of the AArch64 backend

`A64Final`. On the modelled A64 processor (`a64_chip`), with the program's ABI, the code that the generator writes for a function, and its thunk, implement the function's MIR: `compiled_implements` in `src/Theorem.antt`, the AArch64 form of the theorem of that name in `codegen/baseline/refinement/lemmas/Theorem.antt`.

There is a second theorem, the one to read first: `program_implements` in `src/Program.antt`. For a linked program, each of its functions implements its MIR. Its hypotheses are all on the last part of this page.

There is a third, `all_implement` in the same file, which the runtime's theorem asks for: every id implements its MIR, however it is called. It takes x86-64's `HoldsForeign` of `foreign`. The first two say nothing of foreign code.

From `rattle/`:

```sh
bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/a64_final:a64_final_test
```

The parts are proved: the code generator, the linker, the runtime, the loading of a program, and what the generator needs of the processor and of Linux. This library states the theorem that joins them for a compiled program. Nothing builds its hypotheses (`Unproved` and `TableRuntime`) for a compiled program: the theorem of the codegen crate (`aarch64/proofs/codegen`) goes another way, and doesn't use this library's `IsRelocated`. What that theorem and the one of `build` (`aarch64/proofs/build`) say of an executable, with their limits, is in [PORT.md](../../PORT.md#what-is-proved).

It rests on the virtual crate, on the proofs of its lowerings (`virtual/theory`), on the refinement crate over it and on the linking crate (`aarch64/baseline/linking`). What the chip is asked for below them, down to the decoder and the linker's words, is proved (`theory/processor`). The theorem of the refinement crate is used as it is.

## The address space

The statements under this theorem use arm64 Linux's user space of 2 ^ 48 (`aarch64/proofs`), where x86-64 has 2 ^ 47. With x86-64's bound the theorem would hold of no real arm64 process.

## Every hypothesis of `program_implements`

**Nothing on AArch64 builds `Unproved` or `TableRuntime` yet.** So the theorem says that a program that meets the hypotheses below is right, not that a program that our compiler and linker make meets them.

Two scripts test on a real program the hypotheses that reading decides: `tests/unproved.py` on the compiler's object files, and `tests/linked.py` on the linked file and the running process. Their first run found two hypotheses that recipes made false (they are definitions of code but not instructions); both are restated. `tests/runtime.sh COMPILER FILE` writes the definitions of the runtime's objects, and `unproved.py` checks them too when it is given that file. They don't see `codegen`'s byte routines, `target`, or what needs the source program.

Not tested on any program: `holds.tables` (that the recipes, globals and descriptors the compiler wrote are those of the program's types; it takes reading the recipes against the interface files). `holds.needs_fit`, `holds.statics_name` and `holds.thunks_have_code` are not tested either (they speak of the build's choices, which no file has), but they are premises here: x86-64 proves them (`codegen/lemmas/Parts/Holding.antt`, from `function_at`), and the arm64 codegen theorem, which goes another way, does not remove them from this library.

Much of what the compiler has to make true follows from `link` having accepted its input (`Unproved.can_link`): that each definition is well formed, that no code is at a thread local's or refers to Linux's stack, that a descriptor has its thunk, and that the list of pointers is the definitions' own (`baseline/linking/lemmas/Facts.antt`).

The theorem takes `mapped : ProcessImage`, the process as the kernel's model has it (`model/a64-linux`), `Unproved mapped` and `TableRuntime`, for a function `id` that the program has. The linked program, its `Setting` and its `Linking` are not given: they are built from the process's bytes and what follows (`aarch64/baseline/linking/lemmas/Image.antt`). The records also carry what is spoken of: what `link` was given, the list of pointers and of the words of statics that the start code fills in, the inputs' places, the program, the build's choices and definitions, the table runtime's growth (`table_data`, of which nothing else is read), the stack and the thread pointer.

### The process: the kernel has to make true

| Fields of `Unproved` | In plain words |
|---|---|
| `segments_are_in` | Each segment's bytes are at the load address plus its address (`HasSegmentBytes`, `link/specs/Loading.antt`). |
| `is_page_aligned` | The load address is a multiple of 4096. |

Both follow from the model's `ProcessImage-Valid`, which this theorem does not take: `runtime/theory/lemmas/Memory/Items.antt` proves the first from it. It takes pages of 4 KiB.

### The compiler has to make true

Here the compiler is the code generator and the linker.

| Field | In plain words |
|---|---|
| `program` | Where each definition is in the mapped file, and what is there: `link`'s specification, `HasProgram`. |
| `laid_same` | What `link` wrote is the generator's definitions, with veneers where the image is not small. |
| `holds` | The definitions are what the generator should write: each function's code and thunk, its tables (`holds.tables`, x86-64's `HoldsTables`) and descriptors, the table runtime (`holds.table_runtime`), the four runtime routines, and each thread local that the program declares. |
| `can_link` | `link` accepts its input (`CanLink`); `link` ensures that it succeeds on such. |
| `fields` | Each relocation in code is a branch, half of an address (`adrp`, `add`), or, in a recipe, half of a distance. |
| `has_room` | Each relocation is inside its code. |
| `branches_go_to_code` | A branch's target is code among the definitions. |
| `branches_are_at_words` | Each branch starts at a word. |
| `target` | The program's data layout is x86-64's (`x86_64`), which the arm64 build uses too. |
| `depth_fits` | The limit on a type's depth fits in 32 bits, as the type of the compiler's setting does. |
| `TableRuntime.defines` | The definitions have the table runtime's routines as they are listed (`DefinesRuntime`). |
| `TableRuntime.settings_fit` | The runtime's settings lie in the image. |
| `TableRuntime.contents`, `settings`, `settings_size`, `settings_plain` | The runtime's settings are data of the program, of 112 bytes or more, and not a cache. |
| `code_is_sound` (of the runtime theory's `Memory.Mapped`) | `IsSoundCode` of each definition of code as laid out: its fields are AArch64's and inside it, its branches are at words and go to code. |

`runtime/theory/lemmas/Memory/Relocated.antt` takes as a premise of its own that two pointers of one definition are the same or 8 bytes apart. `Mapped` does not ask for it, so the code generator does not owe it; whoever builds `relocated` from that file does (`tables_linked.py` tests it).

### Our start code has to make true

| Field | In plain words |
|---|---|
| `relocated` | When `main` is called, each pointer of the definitions has been filled in, and nothing else in the image has changed outside what the start code writes (`IsRelocated`). |
| `start_names_are_data`, `holes_are_data` | What else it writes is in data, not in code. |
| `top_is_above`, `inputs_are_below`, `top_is_low` | The image and the input strings are below one address in user space. |
| `TableRuntime.writes_start`, `TableRuntime.writes_size` | It writes where the table space is into the runtime's settings. |
| `TableRuntime.space_fits` | The table space is aligned, at least a page and in user space. |
| `TableRuntime.space_hidden`, `space_apart` | The table space has no byte that the image shows (the code, the constants, the settings' 112 bytes), and none of the caches. |
| `TableRuntime.built_in_kept` | Nothing writes the built-in table. |

### The runtime theory's `Mapped`

The runtime theory's lemmas speak of their own `Mapped` (`runtime/theory/lemmas/Memory/Items.antt`), which nothing builds. These are the fields that a real small program still can't have, and what each waits for.

| Fields | What it waits for |
|---|---|
| `process`, `boot`, `file`, `launch`, `is_valid` | Linux: a `ProcessImage-Valid` of the model is assumed, never built. From it, and from `IsStaticPie` and `FitsIn (2 ^ 31)` of the file, `Memory/Items.antt` proves the segments' bytes (`segments_are_in`). |
| `vdso` | Linux: `MappedVdso` of the process is assumed. |
| `code_is_sound` | What `Unproved.fields`, `has_room` and `branches_go_to_code` say of the compiler's definitions, of those the linker laid out. |
| `input_bounds` | The runtime's object: its contract states it (`IsRuntime.input_bounds`, `runtime/specs/Object.antt`), so it needs that contract proved and the object among `objects`. `tables_linked.py` tests it on the runtime's `.defs` object. |

Of what `link` says of the file, those proofs take only what `link` ensures: `IsStaticPie`, and `FitsIn (image_size objects)`, from which `fits_in_reach` (`aarch64/link/lemmas/Program.antt`) gets that the image and its alignment are within 2^31.

`has_strings` and `has_lists` ask `program` to have its offsets of the input strings and their pointers where Linux put them, which `link`'s `HasProgram` leaves free: `program_with_inputs` (`Memory/Inputs.antt`) gives such a `program` from any one and `can_link`.

The other fields come from `Unproved` or `TableRuntime` (`objects`, `program`, `holes`, `can_link`), from the runtime's object (`tables`, `has_page`, `settings`, `has_settings`) or from the source program (`instances`).

### The table runtime's tables

That the tables which are linked in are sound (`tables/model`, `IsLinked`) is no hypothesis: `baseline/linking/lemmas/Recipes.antt` proves it from `program`, `holds`, `defines` and the `TableRuntime` fields above. What the theorem asks of the table runtime's code is proved too (`Serving.antt` and `Runtime.antt` there).

### The kernel has to make true

It makes a process of the file as the model says (`ProcessImage-Valid`, `model/a64-linux`). That, and what follows, is assumed.

- A process and its threads do what the statements about the processor say. A thread starts with the default `FPCR` (`A64Processor.Registers`).
- Pages are 4 KiB (false on a kernel with 16 KiB or 64 KiB pages).
- User space is 2 ^ 48.

### The chip has to make true

No field. It is assumed that the model of the processor (`aarch64/model/a64`) is the processor. The processor has the atomics of ARMv8.1 (LSE): the model runs them without asking for the feature, and a processor without them stops with an illegal instruction. The model orders memory as x86-64 does (TSO). Real AArch64 orders less, so for more than one thread this is an assumption known to be false in general (PORT.md).

### C code that is not ours

Code called through FFI gives no tagged pointers, and no signal handler of its runs near a thread's stack limit. Nobody but its author can make that true.
