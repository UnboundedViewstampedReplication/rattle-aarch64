# The compiler on AArch64

This folder holds what the compiler needs to run on AArch64 Linux and emit AArch64 code: an assembler, and twins of the x86-64 crates that emit or assume x86-64. MIR-level proofs are as they are on x86-64. The backend's own proof is being carried over: see "What is proved" below.

## How a twin replaces its crate

`overlay` lists, by folder, the x86-64 crates that an AArch64 build replaces, and each one's twin. With `RATTLE_BACKEND=aarch64`, `bootstrap/steps.sh` (`overlay`, `dependencies`, `crates`) gives the twin wherever the crate is named, once the twin's `BUILD.bazel` exists. A twin keeps its crate's name and every public item with the same signature, so the crates that use it compile unchanged. This makes the compiler emit code for the machine it runs on; a `--target` choice comes later.

| Crate | Twin |
|---|---|
| `codegen/baseline` (`x64_backend`) | `aarch64/baseline` |
| `codegen/quick` (`flat`) | `aarch64/quick` |
| `runtime` | `aarch64/runtime` |
| `abi/tables` (`tables`) | `aarch64/tables` |
| `abi/ffi/adapters`, `abi/ffi/hosted` | `aarch64/adapters`, `aarch64/hosted` |
| `machine` (new, crate `machine_constants`: a machine's constants for `link`, `object` and `build`; `x86/machine` is already named `machine`) | `aarch64/machine` |

`codegen/quick` has a twin, `aarch64/quick`, which a dev build uses. `codegen/optimizing` stays as it is and is not used on AArch64: an O3 build there is a baseline build.

## Registers

Every register keeps the role that its x86-64 counterpart has in `codegen/baseline/refinement/specs/Convention.antt`, as in the AArch64 stage-0 backend:

| x86-64 | rax | rcx | rdx | rsi | rdi | r8 | r9 | r10 | r11 | rbx | rbp | r12 | r13 | r14 | r15 | rsp | xmm0-7 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AArch64 | x9 | x3 | x2 | x1 | x0 | x4 | x5 | x6 | x7 | x19 | x29 | x20 | x21 | x28 | x27 | sp | v0-v7 |

- Words go in `x0` to `x5` (rdi, rsi, rdx, rcx, r8, r9), and the rest on the stack. Results come back in `x9, x2, x3, x1, x0, x4, x5` (rax, rdx, rcx, rsi, rdi, r8, r9), up to 56 bytes. Floats go in `v0` to `v7`.
- Rattle's code never writes `v8` to `v15`, whose low halves AAPCS64 has callees keep, so code that C calls needn't save them.
- `x6` holds a generic function's tables (r10), `x7` the address for a result (r11), `x28` the distance to the thread locals (r14), and `x27` the stack's limit (r15), with 4112 bytes kept below it.
- A function keeps `x19`, `x20`, `x21`, `x27`, `x28` and `x29`, which AAPCS64 also has callees keep.
- `x16` and `x17` are scratch for a single step: an assembler helper may overwrite them, and so may anything between a call and its target. An indirect call or jump goes through `x16`.
- `x8` holds a system call's number inside the runtime. A system call's routine returns its result in `x9`, as a function returns a word, and leaves `x0` changed, since Linux puts the result there: unlike x86-64's `syscall`, it doesn't keep every argument register.
- A routine of the generic tables (`aarch64/tables`) may change `x0` to `x7`, `x9`, `x16`, `x17`, `x30` and the flags, and keeps nothing below `sp`: its caller lowers `sp` for its arguments and raises it after.
- `v16` to `v19` are scratch for vector and bit-count helpers.

## Frames and calls

- `sp` is always a multiple of 16, at entry too, where x86-64 has `rsp % 16 == 8`. The return address is in `x30`, not on the stack.
- A frame starts with `stp x29, x30, [sp, #-16]!` and `mov x29, sp`, so the old frame is at `[x29]`, the return address at `[x29 + 8]`, and the seventh word on at `[x29 + 16]`, as on x86-64 after `push rbp`. It ends with `mov sp, x29`, `ldp x29, x30, [sp], #16` and `ret`.
- A call to a symbol is `bl`, which the linker fills in (`Field::Branch26`). An address of a symbol is `adrp` and `add` (`Field::Page21`, `Field::Low12`), from `Assembler::refer(RelativeOp::LoadAddress(r), symbol)`.
- Code that isn't compiled, and a stack that overflows, stop with `brk #0` (SIGTRAP, exit 133). A panic is `udf #0` (SIGILL, exit 132).
- **A gap to x86-64:** an executable of 4 GiB or more is refused (`ADDRESS_REACH`), which is as far as an `adrp` reaches from the code to the end of `.bss`. x86-64 links it, through stubs: its manual tests `//tests/config:large_code` (about 7.2 GB of code here, at about 900 bytes a call) and `:large_data` (6.6 GB of statics) link there and not here. Stubs that hold a 64-bit offset would close the gap.
- **A function too large for veneers** (its code and three words for each branch to a symbol pass 128 MiB) is refused on aarch64. x86-64 takes it.
- Code of 128 MiB or more has veneers (`DIRECT_REACH` is one byte under 128 MiB): a `bl` reaches 4 bytes less ahead than back.
- Atomics are single LSE instructions (`ldaddal`, `swpal`, `casal`, `ldar`); ARMv8.1 is required. A MIR fence is `dmb ish` and then a locked add of 0 to a byte of the frame's own (`ldaddalb`): the barrier orders the thread's other accesses, and the add is the atomic update by which the proof's model performs a fence. It costs one atomic more than `dmb ish`.
- After `cmp`, AArch64's carry is set when there is no borrow, the opposite of x86-64. `Below` is `lo`, `AboveOrEqual` is `hs`. After `fcmp` a NaN is unordered: `eq`, `mi`, `ls`, `gt`, `ge` are false and `ne` true.
- `ldr` and `str` take a scaled 12-bit or a signed 9-bit offset. A larger offset goes through `x17`. `add` takes 12 bits, shifted by 12 or not.

## The baseline twin's two ways to emit

`aarch64/baseline` emits through `Codegen` in two ways, into one assembler, so they mix within a function:

- **x86-shaped**, from `src/emit`: the x86-64 instructions that the baseline used, each lowered to AArch64. Most code ports this way with little change. The top of `src/emit` says which flags each lowered instruction leaves and how each condition maps. What it can't lower faithfully it refuses as it compiles, and never emits wrong.
- **native**, `Codegen::emit_native` with its jumps, references and labels: AArch64 instructions as they are. It is the way for thunks and return addresses, flags that live across several instructions, atomics, 128-bit division, vectors and float compares.

## Linux

System calls are named by their x86-64 numbers in the call table, which the language keeps as its interface. The AArch64 runtime gives each its AArch64 number (`bootstrap/backend-aarch64/src/Runtime/Numbers.antt`), and translates what differs: the legacy calls without an AArch64 number into their `*at` forms, open flags, and `struct stat` and `epoll_event` layouts. Pages are 4096 bytes.

## What the linker's proof owes

- A far target of a branch is a multiple of 4 (`HasVeneer.is_target`, `assembler/specs/Loaded.antt`): it is a function or a runtime routine, which layout aligns, or a C function, which the C ABI aligns.
- Each routine of the image starts at a multiple of 4 (`Host.entry_is_aligned`, `baseline/refinement/specs/Host.antt`), for indirect calls and jumps.

## Page size: 4 KiB kernels only

An executable that Rattle links runs correctly only where the kernel's pages are 4 KiB. aarch64 kernels also come with 16 KiB pages (Asahi) and 64 KiB pages (some server distributions). This is read from Linux v6.12 (`fs/binfmt_elf.c`, and `ELF_EXEC_PAGESIZE = PAGE_SIZE` in aarch64's `asm/elf.h`), and was not run: we have no such kernel.

`execve` accepts our `p_align` of 4096 at any page size. It maps each `PT_LOAD` rounded out to whole kernel pages with `MAP_FIXED`, so a page that two segments share gets the rights of the later one, and nothing complains. Our read-only, text and writable segments start on multiples of 4096 only.

- 64 KiB: in a small executable all three start in page 0, which ends up `rw-`, so the first instruction faults.
- 16 KiB: the last page of text that is shared with the data is `rw-`, so a call to code in it faults. The page that read-only data shares with text is `r-x`.

**Fix, its own unit.** The text and the data have to start on multiples of 65,536, which is a multiple of every aarch64 page size, and the two `PT_LOAD`s have to say so in `p_align`. The boundary belongs in a page constant of the target's: `link` already takes `PAGE_BYTES` from `machine_constants`, and AArch64's is `machine/src/lib.rt`. Raising that constant pads every section to 64 KiB, so an executable is at least about 320 KiB. Rounding only the sections before text and before data costs at most about 120 KiB more than today (a small executable is 63 KiB). Raising `Sizes::align` does nothing: it is the `p_align` of the first segment only, and the thread locals' `4096 ≤ align ≤ room + 4096` hangs on it. x86-64's `link` and its proofs don't change.

The places in `link` that hold 4096 (line numbers as of this writing):

- `machine/src/lib.rt`, `PAGE_BYTES`.
- `../link/src/section.rt:15` `PAGE_BYTES`, `:18` `OVERHEAD_BYTES`, `:273` the first section's start, `:370` `in_pages`.
- `../link/src/elf.rt:120` and `:129` the header page, `:149` the segments' `p_align`.
- `../link/src/contents.rt:119`, the alignment a value may ask for.
- `../link/specs/Internal/Sections.antt:51` `in_pages`, a literal 4096, and `../link/specs/Internal/Elf.antt`, the segments' literals.
- `link/specs/Loading.antt`, `Mapped.is_page_aligned`, which also says why rights are per 4 KiB page.

**The runtime, not audited.** It rounds and offsets in 4096s of its own. Linux takes lengths that aren't whole pages for some calls and refuses them for others (`munmap`, `mprotect` of an unaligned address), so each has to be checked at 16 KiB and 64 KiB.

- `runtime/src/pages.rt:186` `round_up_to_pages` (adds 4095) and `:192` `round_down_to_pages` (shifts by 12). Their users are `runtime/src/library.rt:17` (stack size), `runtime/src/launch.rt:66` (the stack's top), `launch.rt:157` (`probe`) and `runtime/src/thread.rt:379` (a thread's region).
- `runtime/src/launch.rt:160`, `probe`: the stack ends "a page" (4096) above the lowest page.
- `runtime/src/launch.rt:24` `MAX_STACK_BYTES`: the stack's random shift is counted as `0x3_ffff` pages of 4096.
- `runtime/src/lib.rt:119` `table_bytes`: at least a page.
- `runtime/src/pages.rt:40` `HUGE_PAGE_BYTES` is 2 MiB, the huge page of 4 KiB kernels. It only feeds `madvise`.
- `runtime/src/vdso.rt:26` and `:28` bound the reading of the vDSO to its first 4096 bytes. A larger page doesn't break that.

**No check at start.** The start code could refuse when `AT_PAGESZ` isn't 4096, but it isn't worth it. At 64 KiB the first instruction has already faulted. At 16 KiB it helps only if `_start` and all that it runs lie outside the shared page, which layout doesn't promise.

## Checking the port

See the [source preview guide](../../../../AARCH64.md) for the build, check commands and results for this revision. The [bootstrap backend](../../../bootstrap/backend-aarch64/) produces the first compiler.

## What is proved

The [proof suite](BUILD.bazel) includes targets for the assembler, virtual instruction lowering, tables, code generator, linker, runtime, processor and Linux model. The runtime crate and its theory have separate checks. The proof of the baseline does not cover the dev generator.

The [final theorem](theory/final/README.md) relates the linked program to MIR under hypotheses. Showing that the compiler's output satisfies those hypotheses is still open. No theorem covers an AArch64 executable built with this preview.

## What the theorem assumes of the processor

**The order of memory.** The model of the machine is x86-64's with this processor's instructions put in: a thread's stores reach memory in their order, and only a load may pass an earlier store of its own thread (total store order). AArch64 allows more: two loads, two stores, or a load and a later store may change places. For a program with one thread that makes no difference. For a program with several, the theorem says something only of a processor that reorders no more than the model does. Atomics and fences are emitted for the real, weaker order (`ldar`, `stlr`, the acquire and release forms of LSE, `dmb ish`), but no proof here speaks of that order.

## System calls outside the theorem

The aarch64 theorem covers the 261 calls of 301 that the routine passes to Linux with only the number and the width of the arguments changed (forms 0 and 1 of `runtime/specs/Calls.antt`). These 40 are built and tested, but not covered: `open`, `openat`, `openat2`, `dup2`, `stat`, `lstat`, `fstat`, `newfstatat`, `access`, `readlink`, `getdents`, `rename`, `unlink`, `mkdir`, `rmdir`, `link`, `symlink`, `mknod`, `chmod`, `chown`, `lchown`, `utime`, `utimes`, `futimesat`, `pipe`, `pipe2`, `eventfd`, `epoll_create`, `inotify_init`, `epoll_wait`, `epoll_ctl_add`, `epoll_ctl_mod`, `time`, `getpgrp`, `semctl_stat`, `fcntl_getfl`, `poll`, `select`, `epoll_pwait`, `epoll_pwait2`. A program that may make one of them is outside the theorem.

The trace and the theorem name a call as the language does, by its row in the language's table, whose numbers are x86-64's. Linux on AArch64 numbers its calls differently, so the aarch64 statement reads the row back from the AArch64 number with the inverse of `numbers` in `runtime/specs/Calls.antt`.

The reason the 40 are left out is the trace. It names the call that the program made, and Linux sees only the registers. Two calls of the language can become one request: `pipe(fds)` and `pipe2(fds, 0)` are both `pipe2(fds, 0)` to Linux, so the model can't say which of the two the program's trace should show. `dup2` and `dup3`, `open` and `openat`, `time` and `clock_gettime` are the same. Covering them needs the theorem's trace to be stated up to "this request stands for that call".
