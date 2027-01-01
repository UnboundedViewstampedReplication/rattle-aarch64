# Files and directories through Darwin's own calls

[main.rt](main.rt) declares `open`, `creat`, `close`, `read`, `write`, `stat`, `fstat`, `mkdir`, `rmdir`,
`unlink`, `opendir`, `readdir`, `closedir` and `__error` as [C functions](../declared/README.md), with Apple's
`struct stat` and the start of `struct dirent`. It makes, reads and lists files and a directory, closes a
descriptor and uses it again, and gets `ENOENT`, `EBADF`, `EEXIST`, `ENOTDIR` and `ENOTEMPTY`. No Linux call
stands between these calls and libSystem.

The same program then does these operations through `std::fs`: it reads a file, takes its size, mode, inode and
modification time, lists a directory with the types, gets the four errors as the library reports them, and drops
a `File`, whose number is then free. Each answer is compared with the declared call's on the same file, so the
library's layouts are checked against Darwin's own answers in one run. The library's error numbers are Linux's:
`ENOTEMPTY` is 39 there and 66 to the declared call.

```sh
python3 -B macos/darwin-files/check.py PREFIX
```

`PREFIX` is a Mac compiler built from this checkout. The check compares the sizes, offsets and numbers that the
program prints with the SDK's headers, follows each declared name from its adapter to libSystem's function,
and compares what the run prints with [expected.txt](expected.txt). A changed number and an adapter without its
call are refused. [calls.c](calls.c), loaded into the program, shows that the library's operations reach
`openat`, `fstatat`, `mkdirat`, `unlinkat` and `fdopendir` of libSystem through the runtime, and a program whose
size is compared with Darwin's `st_blocks` is refused. Run on macOS 27.3, Apple M2 Max.

Limits: the standard library reaches libSystem through the runtime's Linux calls; only the declared bindings
call it directly, and they are a program's own, since a library can't declare C functions. They
have what declared C functions have: one thread, no `-O3`, and contracts that nothing checks. `open` is called
only with `O_RDONLY`, since a declaration can't say its `...`. Standard output still goes through the runtime's
Linux calls. No theorem covers the build or the program. This is a test, not a proof.
