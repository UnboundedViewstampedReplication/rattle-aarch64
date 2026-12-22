# The AArch64 stage-0 backend

`RATTLE_BACKEND=aarch64` has `reference/stage0/stage0.sh` compile a program to an AArch64 Linux executable instead of an x86-64 one, with nothing but AnTT, Bash and the GNU tools, all of which run natively on AArch64. It is a second, unproved backend beside [the proved one](../backend), and leaves that one and its theorem as they are. With the variable unset, every script does what it did.

```sh
RATTLE_MUSL=aarch64-unknown-linux-musl bash -c 'source bootstrap/steps.sh && build_antt'
RATTLE_BACKEND=aarch64 reference/stage0/stage0.sh --unproved crates ./app
```

## What it shares, and what it adds

It is the project `RattleMiniA64`, which mounts `RattleMini` and imports its target-independent modules unchanged: the language of words, items, layouts, objects, arithmetic, operands, scalars, vectors, simple statements, data and the linker's directory, slots and quick layout. Those import x86's `Width` as a type of data, which `A64.antt` maps to AArch64's.

| Module | Twin of | What changes |
|---|---|---|
| `Code` | the emitters of `Code` | Every instruction is four bytes, by the [encoding spec](../../compiler/backend/aarch64/assembler). An offset that doesn't fit its instruction goes through `x17`, a long number through `x16`. Jumps count from their own end, as on x86-64, so `Control` reads the same. |
| `A64` | `X64` | The same roles for the registers: `x9`, `x3`, `x2`, `x1`, `x0`, `x4`, `x5`, `x6`, `x7` for `rax`, `rcx`, `rdx`, `rsi`, `rdi`, `r8` to `r11`; `x29`, `sp`, `x28`, `x27`, `x19` for `rbp`, `rsp`, `r14`, `r15`, `rbx`. Popcount is `cnt` and `addv`. |
| `Streams`, `Commands` | the same | Registers only. |
| `Statements/Calls` | the same | Six words in `x0` to `x5`, the rest at `sp`, a result's address in `x7`, a word back in `x9`. `stp x29, x30` gives the frame of x86-64, with the return address at `[x29 + 8]`. Code that isn't compiled, and a stack that overflows, end in `brk`. |
| `Statements/Atomics` | the same | One LSE instruction each (`swpal`, `ldaddal`, `casal`), so ARMv8.1 is needed. A load is `ldar`, a fence `dmb ish`. |
| `Statements/Floats` | the same | After `fcmp` every comparison is one condition, NaN included. |
| `Control`, `Program`, `Survey`, `Linker` | the same | Imports, aborts as one instruction, and the runtime's markers. |
| `Linker/Header` | the same | `e_machine` is 183. |
| `Runtime`, `Runtime/Numbers` | `Rattle.runtime.specs` | See below. |

## The runtime

The x86-64 runtime is the compiler's own listings, linked by relocations. These routines are functions of where everything is instead: `places`, the linker's markers and `main`'s offset. An address is `adrp` and `add`, a call is `bl`, and no relocation kind is added to `Rattle.object`. Every routine has the same size wherever it goes, as the survey needs.

`Start` does what `Launch.StartCode` does: it records the input bounds, picks the stack's size from `sysinfo` and `getrlimit`, claims the stack by having Linux read its lowest page, fills in the pointer list, ignores `SIGPIPE`, calls `main` and exits with its status. `Spawn` maps a thread's region, or takes one of two cached ones, and `clone`s; the thread runs on that stack with its thread locals at the region's end, and caches or unmaps the region as it exits. `UnmapPages`, `RemapPages`, `Wait`, `Wake`, `report` and a routine for each allowed system call follow the x86-64 listings too. `MapPages` gives no advice on huge pages. A system call takes its words in `x0` to `x5`, which are Linux's own registers.

`Runtime/Numbers` gives each call its AArch64 number by its x86-64 one. The numbers were checked against `asm-generic/unistd.h` of Linux 6.8, but for those from 463 on, which share their numbers across architectures. 29 calls of the allowed list have no AArch64 number (`open`, `stat`, `poll`, `pipe`, `dup2` and others); a function that makes one is compiled as a stub, in the survey as in the build.

## Not yet

- The vDSO's clock: `clock_gettime` is a system call.
- `std`'s constants that are x86-64's: `O_DIRECTORY` and the other open flags, `struct stat`, `std::env::consts::ARCH`.
- Kernels whose pages aren't 4 KiB, which `stage0.sh` refuses.
- The later stages of `bootstrap.sh`, which need an AArch64 code generator, linker and runtime in the compiler itself.

## Tests

`tests/run.sh` builds test programs of the repository with this backend, runs them, and checks them as their `program_test` says. For example `tests/run.sh tests/library/listening`, whose thread wakes the main one through a `Condvar`, exits with 7 as it should.

## Trust

There is no proof. The encoding spec is tested against the GNU assembler (`compiler/backend/aarch64/assembler/tests/encoding/check.sh`), and the rest by running what it builds. `stage0.sh` skips the x86-64 backend's proof, and `assemble.sh` its two theorem gates, and says that no theorem covers the executable.
