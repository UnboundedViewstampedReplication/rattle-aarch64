# Checks on ARM64 Linux

Each folder holds a program and one command that builds it, runs it and then shows that the check
refuses a planted fault. They need an ARM64 Linux machine with glibc, a C compiler, Python 3 and a
built Rattle compiler with its library crates (`--library`, by default `built/` beside the compiler
or `bazel-bin/library`). [common.py](common.py) runs the compiler's steps and links with the C
compiler, so each program is a dynamic position-independent executable. No proof is checked, and no
theorem covers these executables. They are tests, not proofs.

The results below are from kernel 7.0.14 with 4,096-byte pages, glibc 2.39 and gcc 13.3, in a
container in a virtual machine on an Apple Silicon Mac, with the compiler of commit 1c05887c78.

## Processes

```sh
python3 -B linux-arm64/process-control/check.py --rattle PATH
```

[process.rt](process-control/process.rt) starts children with `fork`, replaces them with `execve`
and waits with `wait4`, all declared as C functions. It checks an inherited descriptor and one
closed by `O_CLOEXEC`, the arguments and the environment that the new program gets, a missing and a
non-executable file, waits for one child and for any, and the raw status of exits and signals. Its
34 lines match [the same program in C](process-control/reference.c) and the expected statuses at the
baseline, dev and `-O3 --no-fallback` levels. With the private pipe left open across `execve`, the
check refuses the child's answer.

Limits: the calls are glibc's, not the library's own system calls, and the standard library has no
way to start a process. The parent has one thread. A child that Rattle starts inherits an ignored
`SIGPIPE`, which the program here doesn't test.
