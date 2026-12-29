# Files and directories through Darwin's own calls

[main.rt](main.rt) declares `open`, `creat`, `close`, `read`, `write`, `stat`, `fstat`, `mkdir`, `rmdir`,
`unlink`, `opendir`, `readdir`, `closedir` and `__error` as [C functions](../declared/README.md), with Apple's
`struct stat` and the start of `struct dirent`. It makes, reads and lists files and a directory, closes a
descriptor and uses it again, and gets `ENOENT`, `EBADF`, `EEXIST`, `ENOTDIR` and `ENOTEMPTY`. No Linux call
stands between these calls and libSystem.

```sh
python3 -B macos/darwin-files/check.py PREFIX
```

`PREFIX` is a Mac compiler built from this checkout. The check compares the sizes, offsets and numbers that the
program prints with the SDK's headers, follows each declared name from its adapter to libSystem's function,
and compares what the run prints with [expected.txt](expected.txt). A changed number and an adapter without its
call are refused. Run on macOS 27.3, Apple M2 Max.

Limits: the bindings are a program's own, not the standard library's, which can't declare C functions. They
have what declared C functions have: one thread, no `-O3`, and contracts that nothing checks. `open` is called
only with `O_RDONLY`, since a declaration can't say its `...`. Standard output still goes through the runtime's
Linux calls. No theorem covers the build or the program. This is a test, not a proof.
