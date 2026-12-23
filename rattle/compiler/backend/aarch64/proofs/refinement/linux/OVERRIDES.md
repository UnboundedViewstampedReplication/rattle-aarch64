# What differs from x86-64's text

The files of `compiler/backend/refinement/linux` that are written again for AArch64, with the same relative paths.

- `check.sh`: generates the model and the twin and checks it.
- `lemmas/Follows/Buffers`: the constructors of `IsBetween` have one field fewer (no resume flag).
- `generate.py OUT`: writes OUT/linux, `Rattle.linux` over the model of `model/a64-linux/generate.py OUT`, with the files (`X.antt`) and patches (`X.antt.patch`) of this folder by their paths under `refinement/linux`. It needs `build/mounts-proofs` and writes nothing here. `Rattle.x86_processor` is the copy that `../x86` makes.
- `specs/{Claim,Executable,Internal/Executable,Lemmas/Claim}`: the machine is `a64Isa`, and a host has no features or evidence to show.
- `specs/{NewMemory,Rights}`: a page fault is `accessFault`.
- `specs/Subset`: the next instruction is a word at a multiple of 4 that decodes to one of the subset, or the thread is at the vDSO's clock.
- `lemmas/Follows/Space`: the vDSO's clock returns through `x30`, so a layout promises nothing of a return address.
- `lemmas/Follows/Calls`: the number is in `x8`, the third argument in `x2`; an interrupt changes no register; a trap is at `brk`.
- `lemmas/Follows/Mapping/{Claim,Map,Advise,Unmap,Discard,Layouts,Loaded,Stack}`: aarch64 registers and call numbers, user space of 2^48 bytes (2^36 pages); a program loaded on aarch64 may use the top page, so some bounds are "at most" where x86-64's are "below"; the loader returns to no address.
- `lemmas/Follows/{Sizes,Scene,InSubset,UserSteps,Dispatch}`, `lemmas/Follows/{Signals,Futex,Transfers,Vdso}/*`: aarch64 register names and numbers and the 2^48 bound where changed.
- `lemmas/Instances`: a host has no evidence or features to hand over; `sched_yield` is call 124 (`lemmas/Follows/Futex/Yield`).
- `specs/Lemmas/{Services,Clock}`: the registers are `Registers` of the AArch64 processor (`theory/processor`), as x86-64's are its processor's; the number is in `x8`, the arguments in `x0` to `x5`, the answer in `x0`; own calls have AArch64's numbers, and a row of the language is reached by its number in `runtime/specs/Calls.antt` (`numbers`, checked against every row by `translated`); `clone` takes the stack in `x1`; traps are `svc`, `udf`, and `brk` before `udf`, tested here by `has_byte` and `is_kernel_entry`; a call keeps every register but `x0`, and `sp`, and the next instruction is 4 bytes on. `row_is_no_probe` names the AArch64 number. Clock: the vDSO returns through `x30` and keeps `sp` and `x19` to `x29`, so `Clock` has no `returns_to` and `clock_service` takes no `Clock`; the lent stack is `[sp - 4096, sp)` and its `returns_to` is 0, which means nothing (`HasReturn` of the threads copy asks only the size; a word read from memory would leave `IsFound` no one transfer); arguments in `x0`, `x1`; `service_in` is `none` unless `pc % 4 = 0`, as the processor faults before it fetches there.
- In the statement: system calls are named by the language's names, read back from the AArch64 number (`specs/CallNumbers.antt`, taken by `specs/Observe` and `specs/Executable`). A number that no call of both architectures has gets no name, as a number outside the table does on x86-64: the request stays in the trace under the name "", and no operation is carried out by it.
- In the statement: the kernel serves the calls of forms 0 and 1 only (`passed`, 250 rows of the table and 11 that it hasn't: 261). A program that makes one of the other 40 is outside the theorem: it has no `has_enough` (`runtime/theory/specs/Built.antt`, `has_call_plain`), and this kernel has no service for the translated request.
- `generate.py` patches `refinement/model/process` in the copy it makes, with `../process/*.patch` by their paths under its `src`: the handlers that AArch64 has, a fault's four kinds, and unfolding lines.
- `lemmas/Follows/Signals/Breakpoint`: empty. `brk` has no gate to refuse it: it raises `Exception.breakpoint` and Linux sends `SIGTRAP` (`TRAP_BRKPT`), which `Trap.wp_trap false` follows.
- `lemmas/Follows/{KernelSteps,Stages,Fairness}`: the processor is `a64Isa`, and an interrupt leaves the context as it was.
