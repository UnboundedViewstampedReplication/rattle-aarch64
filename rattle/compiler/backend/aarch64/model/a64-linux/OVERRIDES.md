# What differs from x86-64's model

`generate.py` writes the arm64 model from x86-64's generated text. One line for each file here. `aarch64/proofs/a64_linux_*` check it.

## chip/ (library `X86`)

- `State/Regs`: AArch64's registers, in the shape of x86-64's.
- `State/Interrupt`: the four exceptions a thread of user code can raise here.
- `State/Mode`: user mode is exception level 0.
- `Machine/Processor`: the only entry is the next instruction.
- `Machine/Guest/GuestNotice`: there are no guests. The one constructor is there because `Req` names the type.
- `Isa`: one A64 instruction as requests to the machine, computed by `A64.State`. ASSUMPTION: memory is that of
  x86-64 (TSO), which orders more than AArch64 does.
- `Exec/Interp`: x86-64's functions that serve the memory, without its processor.
- `Exec/Paging`: `guardThen` only.
- `Proofs/Paging`: its two lemmas about `guardThen`.
- `Proofs/Interp`: the soundness and completeness of the memory functions.
- `Machine/Fair`: `Memory-ordered` only.

The modules of x86-64 that rest on its registers, exceptions or modes are left out.

## user/ (library `X86User`), patches to x86-64's text

- `Abi/Bpf`: the architecture value of seccomp.
- `Abi/Commands`: `EP_MAX_EVENTS`, `O_DIRECT`, `SETFL_MASK`.
- `Abi/Elf`, `Abi/ElfNumbers`: the machine of a file is `EM_AARCH64`; no selectors and no `RFLAGS`.
- `Abi/Flags`: `LEGACY_MAP_MASK`.
- `Abi/Limits`: where programs and mappings go, the bits of randomness, the entries of the auxiliary vector.
- `Abi/Sigframe`: the offsets of arm64's `rt_sigframe`.
- `Abi/Signal`: `MINSIGSTKSZ`, the magic numbers of the records, `TRAP_BRKPT`.
- `Abi/Sysno`: AArch64's call numbers. The calls it lacks have numbers above 2^32, which no call carries.
- `Abi/Vdso`: the names are `__kernel_*`, and one of them returns from a handler.
- `Linux/Execve/Stack`: the platform is `aarch64`.
- `Linux/External/{Rows,OpenFiles,Replies}`: the structures whose layout differs: `struct stat` has 128 bytes, `struct semid64_ds` 88, and `struct epoll_event` 16, with its data at offset 8 (`sizeof` and `offsetof` on AArch64's headers). `shmid64_ds`, `msqid64_ds`, `statfs` and `sysinfo` have x86-64's sizes.
- `Linux/Monad`: the number of a call is in `x8`, its arguments in `x0` to `x5`.
- `Linux/Return`: the result is in `x0`, the stack pointer is `sp`, a repeated call steps back over `svc`.
- `Linux/Settings`: `valid` also asks `0 < vdsoStack`. The vDSO's stack is exactly `vdsoStack` bytes here, and with none the model can still find the stack pointer refused and fault. x86-64 needs no such line: its buffer also has the 8 bytes of the pushed return address. It costs nothing, as `vdsoStack` is only an upper bound (`CLAIM.md` L11).
- `Linux/Seccomp`: the registers, and the architecture value.
- `Linux/Signal/Fault`: the four exceptions, with the fault address and `ESR_EL1` in the frame.
- `Linux/Signal/Frame`: arm64's frame; the vector registers are its only extra state. `savedXsave` holds them.
- `Linux/Vdso`: arguments in registers, the return address in `x30`, AAPCS64's scratch registers.
- `Machine/Entry`: `svc` keeps the registers; there are no descriptor tables.
- `Linux/Mm/{Pages,Mmap}`: no page is left out at the top of user space: an address is user's if its page is below `userPages`, a range may end at 2^48 (`theory/tests/linux_facts.c`); the space has `userPages` pages whatever `la57`, which arm64 has not.
- `Abi/Limits`: 48 bits of address, and arm64's stack shift.
- `Linux/Execve/Call`: the arguments of `execve` are in `x0` to `x4`.
- `Linux/Execve/Loaded`: the registers at the start; the stack `AT_MINSIGSTKSZ` asks for; the auxiliary vector as given; the vDSO and its data are below the stack, where `mmap` finds room (arm64's `get_unmapped_area`).
- `Linux/Fork`: `sp`, `x0` and `tpidr` of the child.
- `Linux/Host`: a host is its settings and its vDSO; `Vdso-valid` also says that each function is at a multiple of 4 (`runtime/theory/tests/linux_facts.c`).
- `Linux/Kernel`: the four exceptions, arm64's ranges of unassigned numbers, no `iret`, and the return from a handler through the vDSO. `svc #n`, n not 0, enters as `svc #0` does and appends n to the list of each request that it makes of the world (`relabel`).
- `Linux/Interface`: `Arg.label`, that n.
- `Machine/Kernel`: `KernelEntry.named`.
- `Linux/Prctl`: no `arch_prctl`.
- `Linux/Syscalls`: the order of `clone`'s arguments, and `sp`.
- `Machine/Instance` (new): a program of three instructions runs to exit status 7.
- `Machine/Modelled`, `Machine/Step`, `Machine/UserConfig`: no segments, descriptor tables, restore records or MSRs. `Machine/Step`'s constructor `syscall` enters the kernel with `entryOf r.system.svc` where x86-64's has `KernelEntry.syscall` (and `Exec/Interp.execute` with it): an `svc` of 0 enters as `syscall` does, and one of n, below 65536, as `KernelEntry.named n`.
- `Exec/SystemRegs`: user code is exception level 0, and `svc` is 0.
- `Exec/Stack`, `Proofs/Stack`: the platform name is a byte longer.
- `Exec/Load`: what `execve` leaves in AArch64's registers.

Left out of `user/`: `Proofs/Plain`, `Proofs/Subset`, `Proofs/Tidy`, `Proofs/Proved` and
`Exec/PlainHost`, which speak of x86-64's instructions only. Of `chip/`, `Exec/GuestPaging`,
`Proofs/GuestPaging` and `Exec/EarlyReads` are left out as well.
- `abi.py ABI_DIR`: compares the constants, the layouts and the call numbers with the headers of the machine.
- `check.sh [chip]`: generates and checks.
- `Exec/Interp.antt`: no `admitsMsr`. `Exec/Load.antt`: the stack shift is 2^18 pages.
- `Theorems`: `ValidHostExists` asks no evidence, features or XSAVE of its host; no `SubsetSuffices`, which speaks
  of instruction sets.
- `Proofs/ValidHost`: a host whose processor reports nothing, with every choice of the memory model, the usual
  settings and no vDSO, as x86-64's host has none.
- `Proofs/Interp`, `Proofs/Fair`: no MSR read, no XFD, no emulated access; `UserMode` is EL0 alone.
- `Proofs/Load`: `sp`, 48 bits, arm64's layout numbers, a platform name of 8 bytes, a vDSO below the stack. `loadedLow` says where a movable file starts.
