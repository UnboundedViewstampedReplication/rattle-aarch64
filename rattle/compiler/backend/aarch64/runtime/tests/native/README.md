# Running the AArch64 runtime

The twin of the runtime makes machine code, so a compile doesn't say whether it works. `./run.sh`, on AArch64 Linux, builds the object that the compiler would link, as a program, and runs it. It uses a `rattle` compiler (`RATTLE`, or `rattle` on the path) and the GNU toolchain, and works in `WORK` (by default a new directory).

`run.sh` compiles the twin and the assembler, with nothing proved, next to stand-ins for `object`, `base` and `limits` (`harness/`), and `harness/gen` writes the object as assembly text. An instruction that has a relocation is written with its symbol, so `as` and `ld` do what the linker will.

| Test | What it runs |
|---|---|
| `c/tests_a.c` | The calls with a layout or a flag that differs (`stat`, `open`, `fcntl`, `epoll`, `getdents`, `utimes`), the legacy ones (`poll`, `select`, `dup2`, `pipe`, `mkdir`, `rename`, `link`, `time` and the rest), and `map`, `remap`, `wait`, `wake` and `report`. The expected results come from libc and the kernel. Every `u32` argument is passed with its upper half dirty. |
| `c/tests_b.c` | `_start` as the entry of a program with no libc: the inputs, the pointer list, the stack claim, the vDSO clock, `spawn` with its region cache and thread locals, `SIGPIPE`, and the exit status. Run with several `ulimit -s` by hand to see the claim change. |
| `c/tests_c.c` | The libc form of the start, entered from a libc `main` as the hosted one will. |
| `c/tests_d.c` | `set_up_library`. |
| `out/tests_e.c` | The helpers of `src/ops.rt`, from `harness/helpers.rt`: constants, additions with `sp`, comparisons, and loads and stores too far for one instruction. |

A test that fails prints its line and what it got. `harness/helpers.rt` has to be a file of the crate, since the helpers are private.

What this doesn't cover: the start with tables to make, which needs the tables runtime, and a kernel with pages of another size than 4 KiB.
