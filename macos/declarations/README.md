# Darwin declarations against the SDK

The [Mac layer](../../rattle/compiler/backend/aarch64/macos/README.md) answers a
program's Linux system calls with libSystem's functions. [darwin.tsv](darwin.tsv)
declares what it takes for granted about them: the calls, the functions behind
each, their types, and the layouts and numbers. The audit compares every row with
the SDK's headers while compiling. **It runs none of these calls, and no proof
covers them.**

```sh
python3 -B macos/declarations/audit.py --unchecked   # check the table, list what stays open
python3 -B macos/declarations/test_audit.py -v       # also change the table, the SDK and the layer
```

This needs a Mac with the Xcode command line tools and no Rattle compiler.
`SDKROOT` selects another installed SDK.

## The table

| Rows | Kind | What the compiler checks |
| --- | --- | --- |
| 90 | `call` | The functions behind each of the 88 call numbers. `start` and `library` have those outside calls |
| 121 | `function` | The type: result, every argument and whether more may follow |
| 3 | `value` | The type of `errno`, `stderr` and `mach_task_self()` |
| 49 | `type` | The C type behind a name, or a structure's size and alignment |
| 71 | `field` | Offset and type, and so the size and the sign |
| 262 | `constant` | The number, as 128 bits, so that -1 is not the largest unsigned number |
| 17 | `macro` | What it computes for a few numbers, such as `WEXITSTATUS` |
| 4 | `unchecked` | Nothing. The row says why |

Types are written with C's own names: `ssize_t` stands as `long`. A typedef
that changes its width can't hide behind its name.

**The table is complete.** [audit.py](audit.py) reads `shim.c`, its headers and the
assembly beside it with the compiler's preprocessor and parser, as built for a
program and for a [library](../library/README.md), there with and without the
options for panics and the start. Each SDK function, type, field and constant that
one of these builds uses needs a row, and each row needs a use. The functions of a
call are found by following its number through the code. A condition that depends
on anything else counts both ways, so a call can have a function too many but not
one too few.

**`same` rows** go between the program and Darwin as they are, such as an `iovec`
or the mode of a file. Linux needs the same number or layout there. On Linux
`audit.py --linux` compares them with the headers of that machine. The rows that
no source names, such as `DT_DIR`, were collected by hand. The audit can't tell
if one of those is missing.

**`since`** gives the first SDK known to have three names that the layer uses only
if they exist: `dup3`, `pipe2` and `MADV_ZERO`.

The numbers were first read from Apple's headers, not from a second source. So
the audit shows that nothing has changed since and that the layer and the SDK
fit. For the `same` rows Linux's headers are the second source.

## What was tried

On 2026-12-28, with Apple clang 21 on an M2 Max with macOS 27.3:

* **All rows agree** with SDK 27.3 and SDK 26.5, and the table has every use. SDK
  26.5 has no `dup3` and `pipe2`, so those two rows wait there.
* **Every row can fail.** 1,297 altered copies of the 523 checked rows, such as
  another offset, number, result or argument, each failed, and nothing else did.
* **A changed SDK shows.** Thirteen changes were made in copies of its headers: a field's
  size, sign or place, a constant, a missing name, a result, an argument, a macro
  and the width of `socklen_t`, which reaches 13 rows. Just the rows about the
  change failed.
* **A changed layer shows.** A new function, field, constant or call without a row is
  refused, and so are a missing call and a row that lost its use. So it is in the
  parts that only a library has.

The 130 `same` rows agree with the headers of Linux 6.8 and glibc 2.39, on x86-64
and ARM64. The headers of SDK 15.1, 15.5 and 26.4 that Zig ships agree as well. They
lack the two for `mach_vm_copy` and the `os_sync` functions, whose rows were not
tried there.

## What stays unchecked

`--unchecked` prints the names. In short:

* **Behaviour:** when a call fails, with which error, whether it blocks or is
  atomic. [Four calls](../replies/README.md) have such a test.
* **Untyped arguments:** what follows the named arguments of `openat`, `fcntl`
  and `ioctl`, and what a `void *` points to, as in `setsockopt`. The structures
  themselves have rows.
* **Unused parts:** other fields of the same structures, such as `st_flags`.
* **Errors without a translation:** 27 error numbers of the SDK, such as
  `EPROCLIM`. The layer turns them into `EIO`.
* **libpthread's thread slots,** which `gate.s` reads through `TPIDRRO_EL0`. No header
  describes them. Each thread checks its own when it starts.
* **The running system:** headers describe an SDK, not the kernel or the libSystem
  that a program meets.
* **The rest of Rattle's side:** the six types in [lib.rt](../darwin/library/lib.rt) are
  compared with Apple's widths. The Linux declarations in `std` are not part of this.
