# Linux and libc runtime object comparison

[The check](run.sh) compares all definitions emitted by
[`runtime::object` and `runtime::unproved_object`](../../../../../rattle/compiler/backend/aarch64/runtime/src/lib.rt)
with a cached control from before the syscall and slot changes. The
[dump driver](dump.rt) uses the native harness settings, all calls, no
fills and 4112 bytes of reserve. It captures the code bytes, imports,
definitions, zeroed data and relocations before linking.

The original Linux entry point remains byte-identical across 312 code
definitions. The unproved Linux and libc links have different startup
routines, each compared with its own original. [The receipt](checked.txt)
covers both objects.

| Checked | Linux | libc |
| --- | ---: | ---: |
| Selected wrappers fenced | 93/93 | 93/93 |
| All SVC sites with DMB ISH on each side | 328 | 329 |
| Slot CASAL sites with CBZ X9 to the adjacent instruction | 2 | 2 |
| Internal branch targets | 271 | 292 |
| Changed branch displacements | 39 | 39 |
| Relocations | 104 | 105 |
| Moved relocation offsets | 81 | 86 |

[The comparator](compare.py) matches the original words against each
candidate. It consumes only the specified insertions, mapping each old
destination to the beginning of its new prefix. Every internal branch
retains its opcode and non-displacement fields and must reach that mapped
destination. Each relocation retains its placeholder, field and target.
All remaining words must match. [The wrapper check](check.py) also verifies
the expected X8 number, SVC label and X0 to X9 result move for each of the
93 calls.

The previous unfenced result, `wrappers=93 bracketed=0 missing_pre=93
missing_post=93` with exit 1, still describes **only the stock
`runtime::object` control**. Both current `runtime::unproved_object`
starters pass with 93 bracketed wrappers.

This checks production generator output with native harness stand-ins.
It does not run the generated routines, verify a final executable or
establish kernel memory ordering. [The local ISA proof](../fences/README.md)
covers the instruction sequences.

## Reproduce

On AArch64 Linux, use the staged compiler and matching pre-change crates
from the [native harness](../../../../../rattle/compiler/backend/aarch64/runtime/tests/native/run.sh).
Use revision `9f6ebc0fe` for the original runtime. Set `OW_CRATES` to the
harness's `$WORK/crates` directory. Keep that control intact. The runner copies dependencies into separate temporary
directories. It recompiles the current object stand-in, assembler, runtime
and dump driver using the harness's crate driver, and builds the control
driver against its original matching interfaces. It needs Bash, GNU
coreutils, sed and Python 3.

```sh
RATTLE=/path/to/rattle OW_CRATES=/path/to/work/crates \
  bash arm64-evidence/ow/services/proof/runtime/run.sh
```
