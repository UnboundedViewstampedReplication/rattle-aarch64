# WC13. 52 encoding cases

52 instructions of 31 forms, each with its operands: the 26 forms of [WC12](../oracle/README.md), twenty of
them with a second set of operands, and `prfm`, `udf`, `brk` and `svc`, which are the five kinds of
instruction (`Prefetch`, `Undefined`, `Breakpoint`, `Syscall`, `SyscallNamed`) that had no vector in the
[hardware sample](../../../rattle/compiler/backend/aarch64/model/tests/vectors/README.md) that runs on. For each case:

| Column | What it is |
| --- | --- |
| ours | The word that the Rattle assembler emits |
| Apple as | The word of the same line of assembly, read from the linked program |
| M2 Max | Apple's word run once in a signed program: PC, X0 to X5, X30, NZCV and 32 bytes of memory, before and after. `udf` and `brk` end in `SIGILL` and `SIGTRAP`, caught at the instruction. |
| AnTT | The A64 model decodes that word to the named instruction, and `run_word` of the state before gives the state after |

One command checks the records, prints the table and the mutations:

```sh
python3 -B arm64-evidence/wc/cases/cases.py
```

The `svc` cases are not run. After `svc` the state is the kernel's work, so a program cannot see the state
that the model speaks of. Their expected state is written in `cases.py`: PC moves by four and nothing else
changes. The model reads `mul` as `madd` with the zero register, which is what the word is.

## The 15 mutations

Each names, before it runs, the column and the cases that have to fail, and the check requires that nothing
else in the table changes. Twelve change one place of the assembler's encoder, and fail in `ours`. Three
change one place of a copy of the model (the link address of `bl` and `blr`, the sense of `cbz`, the PC
after `prfm`), and fail in `AnTT`. They are listed in `cases.py`.

## Replay

1. On AArch64 Linux, with `RATTLE` and `OW_CRATES` as in [WC12's replay](../oracle/README.md#replay):
   `bash arm64-evidence/wc/cases/run.sh words OUT`.
2. On an Apple Silicon Mac: `python3 -B arm64-evidence/wc/cases/cases.py mac OUT`.
3. On AArch64 Linux, with `ANTT` set to a checker and `MOUNTS` to the proof mounts (made in `rattle/` by
   `MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs bootstrap/mounts/generate.sh`):
   `bash arm64-evidence/wc/cases/run.sh antt OUT`.

The files of `OUT` are those of `records/`.

## Limits

These forms, finitely many operands, one chip (Apple M2 Max, macOS 27.3). A case that passes says nothing
about other operands, other registers, other memory, more than one instruction or the compiler. The
Lean records of WC12 cover the earlier 26 forms only and weren't repeated.
