# What four calls answer and write on a Mac

A Rattle program on a Mac asks [gate.s](../../rattle/compiler/backend/aarch64/macos/gate.s)
and [shim.c](../../rattle/compiler/backend/aarch64/macos/shim.c) for what Linux
would answer. These checks force `read`, `close`, `fstat` and `getsockname` to
succeed and to fail, and compare each answer, error number and written byte.
Three more cases give `write`, `pread` and `pwrite` a count above 2^31.
They are finite tests. **No proof covers these programs.**

```sh
python3 -B macos/replies/test_replies.py -v
```

This needs Apple Silicon and the Xcode command line tools, or ARM64 Linux and
`cc`. It needs no Rattle compiler.

## How it checks

[guest.c](guest.c) prints one line for each of 73 cases: the 64-bit answer, the
range of bytes that the call wrote, and their values. It is built three ways.

| Program | Who answers | Expected lines |
| --- | --- | --- |
| Linux | The kernel | [linux.txt](linux.txt) |
| Mac layer | The gate and the shim, entered as compiled programs enter them | [linux.txt](linux.txt), with three differences |
| Mac, `-DDIRECT` | libSystem itself, for these calls | [darwin.txt](darwin.txt) |

* **Bounds:** each destination lies in 64 KiB of fill bytes between two pages
  without access. Every case runs at four places, also right against each of
  those pages, and with three fill bytes. So a byte written anywhere in the
  block shows, whatever its value.
* **Widths:** an answer is compared as 64 bits, so -9 cannot pass as
  4294967287. A file of 5 GiB, a count above 2^31 and descriptors with a high
  half that is not zero are among the cases. `-DDIRECT` also checks the widths
  that Apple's headers give the four results.
* **Errors:** bad descriptors (`EBADF`, also for -2 and -100, the working
  directory of Darwin and of Linux), empty pipes and sockets (`EAGAIN`), a
  folder (`EISDIR`), a socket without a peer (`ENOTCONN`), a file as a socket
  (`ENOTSOCK`) and bad pointers (`EFAULT`). Darwin has other numbers for three
  of these: 35, 57 and 38 instead of 11, 107 and 88.

The test then plants 13 faults in copies of the Mac layer, one at a time, such
as an error of 32 bits, a status that is 8 bytes too long or a name longer than
its room. Each has to change the line of its case.

## A compiled program

[program.rt](program.rt) makes the same four calls through `std::os::linux`,
with 16 guarded bytes on either side of each slice. A status has 144 bytes
there, since the runtime turns Linux's 128 into x86-64's layout.

```sh
python3 -B macos/replies/check.py "$KIT/bin/rattle-host" programs --library "$KIT/share/rattle/library"
```

[check.py](check.py) builds it with Baseline, Quick and O3, and runs the Mac
programs. The ones in `programs/linux` have to print [program.txt](program.txt)
on ARM64 Linux too.

## Results

Everything passed on 2026-12-27 on an M2 Max with macOS 27.3, and on Linux 7.0
in a container on that Mac. The three cases with a large count were added on
2026-12-28 and passed on both. The compiled programs came from the kit with source
7114c5508.

The first run found one fault. Darwin refuses to read more than 2^31 - 1 bytes
at once with `EINVAL`, and the shim passed that on, where Linux reads up to
0x7ffff000 bytes. The library passes all the room of a vector as the count, so
`read_to_end` failed with room for more than 2 GiB. `rat_read` now has Linux's
limit. Since 2026-12-28 `write`, `pread` and `pwrite` have it too, where a
`write_all` of more than 2 GiB would have failed.

These differences are left:

* `getsockname` with a null pointer or a length of -1, the three lines in
  [test_replies.py](test_replies.py). Safe Rattle code passes neither.
* `fstat` or `getsockname` to an address without access, which is not null.
  Linux answers `EFAULT`. The shim writes there itself, so the program ends.
  This is from the source, and no case tries it.
