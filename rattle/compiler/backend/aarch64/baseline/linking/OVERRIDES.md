# What differs from `codegen/common/linking`

The AArch64 text of the crate `Rattle.x64_linking`, as far as it is written: what `Host` and `IsCompiledAs` (`refinement/specs/Host.antt`, `Lemmas.Theorem`) take from the objects. From `rattle/`, `bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/x64_linking:x64_linking_test` checks it.

- `specs/Objects.antt`: of x86-64's `Objects.antt`, what `Host` and `IsCompiledAs` need. The copy, fill and compare routines are native code (`DefinesNativeRoutine`), and the remainder routine stays virtual. `Choices` and the fields of `HoldsCode` are x86-64's, but for the routines. A function of the optimizing backend is `RunsWhenLinked`, x86-64's. Not here: `HoldsStatics`; `FitsBackend`. `specs/Lib.antt` and `specs/Lemmas.antt` list what is written.
- `specs/Program.antt`: only `DeclaresLocals`. `HoldsProgram` is for the crate's theorem, which AArch64 leaves out until `refinement/linux` has a twin, and it rests on O3's `HoldsForeign`.
- `lemmas/Words.antt`: x86-64's, with addresses below 2 ^ 48 and without an unused import.
- `lemmas/Functions.antt`: `has_tables`, `host` (x86-64's `host_at`, over any chip), `x86`, `is_compiled` (`is_planned` and `has_thunk`) and `implements`, for either backend's function. What x86-64 takes from the loaded process of `runtime/theory` and from the table runtime's proofs is given instead:
  - `Loads`: each definition of code is loaded at its symbol's address, and empty code has the address of what follows it;
  - `descriptors`: each function's descriptor is loaded, with the address of its thunk;
  - `NamesTables`: the tables that the refinement sees are the build's, at the symbols' addresses (x86-64 has it from `linking_for`);
  - `ServesTables`: what the table runtime's proofs give, and from it `HasTableRuntime` (`has_runtime`);
  - `is_linked` (`IsLinked`) and `entry_is_aligned`.

  `host_is` says what `host`'s setting and linking are, since `host` doesn't unfold outside the module.

`Values.antt`, `Statics.antt`, `Holes.antt` and `Tables.antt` of x86-64 are not here. They prove what is given above, and the process start's facts, from the loaded memory that `runtime/theory` describes.
- `lemmas/Veneered.antt`: only AArch64. `is_loaded`: what the linker lays out for a definition of code, `with_veneers reach code`, mapped at `base` and filled in, is `IsLoaded image base code`, its branches going to the veneers.
- `lemmas/Loading.antt` (aarch64 only): what the linker writes for each definition is `Loads` once mapped, from the layout facts in its `Written` record. `Loads.empty` takes the following code, since `has_labels` wants both definitions to be code.
- `lemmas/Placed.antt` (aarch64 only): the linker half of the facts that `Loading` takes, from `HasProgram` over `Mapped`.
- `lemmas/Relinked.antt` (aarch64 only): `laid_same`, that `as_linked objects` has the compiler's definitions, each laid as `laid` says. It takes `StubsAreVeneers`, which `proofs/object/lemmas/Stubs.antt` shows (`stubs_are_veneers`).
- `lemmas/Image.antt` (aarch64 only): from `link`'s `HasProgram` over `Mapped`: the `Linked`, `Image` and `Setting` (`linked_of`, `image_of`, `setting_at`), the `Linking` with `NamesTables` by construction, `IsLinked`, `entry_is_aligned` and the descriptors. x86-64 takes these from the process (`runtime/theory/lemmas/Memory`).
- `lemmas/Runtime.antt` (aarch64 only): `serves_tables`, which is `ServesTables` with the table runtime's proofs, given `HasRuntime`.
- `lemmas/Serving.antt`: of x86-64's `Serving.antt`, `has_runtime` (`HasRuntime`), over `Image`'s `linked_of` and `image_of`. Hypotheses: the table runtime's object is its listings (`DefinesRuntime`), `Loads`, the tables' `IsLinked`, the two words of the settings that the start code writes, the built-in table's address (`base`'s), that `link`'s objects are well formed, and that the settings' 112 bytes are inside the program.
- `lemmas/Recipes.antt`: x86-64's `Recipes.antt` (the facts of the load) and `Serving.antt`'s `tables_are_linked`, from `link`'s `HasProgram` and not from the process: `tables_are_linked` gives the tables' `IsLinked`, and `linking_is_linked` gives it of `linking_of`. `Rattle.table_linking` is `abi/tables/linking`, with the two copies of `aarch64/proofs/abi/tables/linking`. Hypotheses: the compiler's facts (`HoldsTables`, the descriptors, the built-in table's definition), the depth bound, the start code's table space, the settings' definition (112 bytes or more, not the cache's), and that nothing writes the built-in table.
- `specs/Statics.antt`: x86-64's, with placements below 2 ^ 48.

`specs/Fills.antt` is x86-64's text, unchanged.
- `specs/Foreign.antt`: `RunsAsForeign` is stated over baseline's refinement `Host` (`refinement/specs/Host.antt`), with `ImplementsOwn` on its processor, where x86-64 states it over O3's `X86` context. It promises the same of the code and doesn't wait for O3, which has no AArch64 text. When O3's AArch64 interface exists, its context has to give this `Host` (x86-64's `host_of`), or this statement has to change with it. Two premises of x86-64's have no counterpart and are not there: `machine.uses_avx512 ≡ uses_avx512` (the record keeps the unused argument, so that its users read as x86-64's) and the context's `IsVersion3`. Without them a backend has to prove more, not less. `lemmas/Foreign.antt` is x86-64's `specs/Lemmas/Foreign.antt`, unchanged.
