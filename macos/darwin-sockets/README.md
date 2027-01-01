# Sockets and pipes through Darwin's own calls

[main.rt](main.rt) declares `socket`, `bind`, `listen`, `accept`, `connect`, `getsockname`, `socketpair`, `pipe`,
`send`, `recv`, `read`, `write`, `close`, `unlink` and `__error` as [C functions](../declared/README.md), with
Apple's `sockaddr_in` and `sockaddr_un`. It sends bytes over TCP on 127.0.0.1, a local socket with a name, a pair
and a pipe, reads the end of a closed one, and gets `EADDRINUSE`, `ECONNREFUSED`, `ENOENT`, `ENOTSOCK`, `EBADF`
and `EPIPE`. It closes what it opens, and a new pipe gets the old one's numbers.

```sh
python3 -B macos/darwin-sockets/check.py PREFIX
```

The check is that of [files](../darwin-files/README.md): layouts and numbers against the SDK's headers, each
declared name followed to libSystem's function, and the output against [expected.txt](expected.txt). Run on
macOS 27.3, Apple M2 Max.

Limits: those of the files program. The bindings are a program's own, one thread, no `-O3`, contracts that
nothing checks, and no theorem. `EPIPE` comes back because the program starts with `SIGPIPE` ignored.
