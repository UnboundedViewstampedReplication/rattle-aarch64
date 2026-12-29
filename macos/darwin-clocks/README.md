# Clock and signals through Darwin's own calls

[main.rt](main.rt) declares `clock_gettime`, `nanosleep`, `fork`, `waitpid`, `sigprocmask`, `sigpending`,
`sigwait`, `raise`, `kill`, `_exit` and `__error` as [C functions](../declared/README.md), with Apple's
`timespec` and `sigset_t`. It reads the monotonic clock around a sleep. A child holds `SIGUSR1`, sends it to
itself, sees it pending and takes it with `sigwait`; a second child that doesn't hold it ends by it. It gets
`EINVAL` and `ECHILD`.

```sh
python3 -B macos/darwin-clocks/check.py PREFIX
```

The check is that of [files](../darwin-files/README.md): layouts and numbers against the SDK's headers, each
declared name followed to libSystem's function, and the output against [expected.txt](expected.txt). Run on
macOS 27.3, Apple M2 Max.

Limits: **no handler function runs.** A declared C function takes no function pointer, so `sigaction` can't be
given a handler and its structure isn't used; the signal is taken with `sigwait`. Otherwise those of the files
program: the bindings are a program's own, one thread, no `-O3`, contracts that nothing checks, and no theorem.
