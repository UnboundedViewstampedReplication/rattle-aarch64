# The proofs as Bazel builds them

The proof libraries in `model/`, `theory/` and the twins are plain `antt` projects. A folder here puts one of them, or x86-64's files with AArch64's in their place, into a crate that Bazel checks ([BAZEL.md](../BAZEL.md), "Proofs over the A64 chip"). The labels and what is proved are in [PORT.md](../PORT.md#what-is-proved).

| Folder | What it proves or holds |
|---|---|
| `a64_model` | the model of the processor (`model/a64`) |
| `a64_small` | the small machine that the lowerings are proved on (`theory/small`) |
| `a64_native` | the native fragments run on it (`theory/native`) |
| `a64_processor` | the processor follows the small machine (`theory/processor`) |
| `a64_chip` | the chip that the generator's proof runs on (`theory/chip`) |
| `a64_x86_words`, `a64_x86_process`, `a64_x86_processor` | x86-64's words, process and processor libraries over the AArch64 model |
| `a64_linux_chip`, `a64_linux_user`, `a64_linux_claim` | the model of an AArch64 Linux process, and what is claimed of it (`model/a64-linux`) |
| `a64_translate` | the calls that the runtime translates (`runtime/theory/translate`) |
| `a64_runtime_theory` | the loading, start code, threads and system calls (`runtime/theory`) |
| `virtual_specs`, `virtual_theory` | the specs of the lowering, and what the lowered code of each instruction does |
| `a64_final` | the joining theorem of the generator (`theory/final`) |
| `o3_graph`, `o3_interface`, `o3_refinement`, `o3_tracking` | x86-64's crates over the generator, proved over AArch64's |
| `assembler_theory` | the assembler's theory crate |
| `x64_refinement` | the code generator implements MIR, over the virtual chip |
| `x64_backend` | the contracts of the generator's twin, which are x86-64's |
| `x64_linking` | the linking of the generator's output (`baseline/linking`) |
| `baseline_specs`, `tables_specs`, `recipes_specs`, `linking_specs`, `object_specs` | specs put together for the crates that read them; nothing proved by themselves |
| `link` | the linker's twin with its specs and proofs |
| `codegen/common` | the crates over the generator, proved |
| `object`, `abi/tables`, `build`, `flat_ir`, `flat_machine` | AArch64's copies of x86-64's files, each with its `OVERRIDES.md` where files differ |
| `o3_layout`, `o3_assemble`, `o3_emit`, `o3_mid`, `o3_rules`, `o3_bytes`, `lanes_theory`, `x64`, `x64_theory`, `x64_select_theory` | the crates of the O3 generator, and what its proofs use |
| `assembled`, `beside`, `cat`, `inlined`, `folded`, `recurred`, `pruned`, `one_thread`, `rewrite_theory`, `specialized` | the crates above the generator, up to what the compiler builds |
| `refinement/function`, `refinement/threads`, `refinement/process` | x86-64's refinement libraries with 48 bits of user space |
| `refinement/x86`, `refinement/linux` | the processor library and the last step to Linux, written again for AArch64 |

`addresses.py` makes the copies that differ only in the bound of an address, 2 ^ 48 for 2 ^ 47; `addresses.py --check` fails if one is out of date.

## The buffer of a Mac write

`refinement/macrun/specs/Lemmas/Bytes.antt` proves, of the assumed Mac turns: the image's bytes are
addresses from 4 KiB up to 2^47, and every turn of a run keeps all mapped bytes there; what a thread
holds of a buffer that it hands to the kernel is what the machine has there, the turn that shows the
request shows those bytes, and every state of a run shows only what its source does. A list that
differs from the buffer, and a buffer that reaches 2^47, are in no run. A thread that has entered a `write` can take both of its
turns, so these states exist.

| what | theorem |
|---|---|
| the range of valid addresses, at the launch and kept by every turn | `image_valid`, then `run_keeps`; `buffer_valid` applies them to a buffer |
| the turn sees the bytes that the source sends | `held_bytes`, `shows_them`, `run_shown` |
| a differing byte is in no run | `differing_byte_refused` |
| a buffer outside the range is in no run | `past_bound_refused` |

    bazel test --define=a64_logic=on --define=a64_assembler=on \
        //compiler/backend/aarch64/proofs/refinement/macrun:macrun_test

Limits, each a named premise and none assumed in the trusted text: no turn of the run maps a byte at
or above 2^47 (the thread machine lets the kernel map up to 2^48); every byte that the host calls
loaded, and every byte mapped at the start, is from 4 KiB up to 2^47; the room for the main stack
ends by 2^47; the thread theorem's conclusion, `FollowsSource`, is taken for the process. A theorem
about Mac turns, not about a running Mac image.
