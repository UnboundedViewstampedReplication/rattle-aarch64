# Checked and unchecked Darwin programs

```sh
python3 -B macos/hostcompare/compare.py "$PREFIX" --cache "$CACHE"
```

`$PREFIX` is an installed kit with the hosted compiler. Four programs are built
twice, by the baseline compiler and by `rattle-mac --prove`, and run natively:

- [processes](processes.rt): two processes joined by a pipe; in the error path the
  sender ends without sending.
- [files](files.rt): write and read back; open a path that doesn't exist.
- [threads](threads.rt): four threads that each drop a guard; a fifth that returns
  an error and still drops its guard.
- [sockets](sockets.rt): a loopback transfer; connect after the listener closed.

Each must give the expected status and output, the same for both builds.
`--control` changes one byte of an expected output and has to fail.

The verified host model is the ARM64 Linux one, and the verdict is about the MIR
only. Nothing verifies Darwin, its runtime or the executable. The programs are
`#[unconfined]`, so no contract says what they print. The default standard library
has no child process API: the two processes are started by the script. Measured on
macOS 27.3, M2 Max.
