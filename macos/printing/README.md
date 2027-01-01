# Print numbers with and without buffers

One program prints the same numbers in eight ways, to a pipe or a file. The
check compares every byte, sees when each byte arrives, counts the system
calls, and makes the system take only part of a write. It is a finite test.
**No proof covers these executables.**

```sh
python3 -B macos/locking/build.py /path/to/rattle-host "$PWD/print-programs" \
  --source macos/printing/guest.rs
rustc --edition 2024 -O macos/printing/guest.rs -o print-programs/rustc
python3 -B macos/printing/check.py print-programs/macos/* print-programs/rustc
```

`build.py` needs Apple Silicon, the Xcode command line tools and a trusted
hosted compiler, such as `rattle-host` from the
[developer package](../package/dev/README.md). It builds [guest.rs](guest.rs)
for both systems with each of the three code generators. On ARM64 Linux, with
Python 3.9 or later and a C compiler, run

```sh
python3 -B macos/printing/check.py print-programs/linux/*
```

[Our results](results.json) are from macOS 27.3 on an M2 Max and from Linux 7.0
in a container on that Mac. All six Rattle programs passed, and so did rustc's.

## System calls

Each way prints 10,000 rows of 25 numbers, 3,665,596 bytes in all. The last
prints 1,000 rows, and "no line break" prints 10,000 numbers and spaces. The
number of writes was the same for the three code generators and both systems.

| Way | Rattle's writes | Rust's writes | All calls, Rattle on Mac | Rust on Mac | Rattle on Linux |
| --- | --- | --- | --- | --- | --- |
| `println!` | 10,001 | 10,001 | 10,024 | 10,018 | 10,010 |
| `writeln!` to a locked `Stdout` | 10,001 | 10,001 | 10,024 | 10,018 | 10,010 |
| `print!`, no line break | 201 | 201 | 224 | 218 | 210 |
| `BufWriter` around `Stdout` | 889 | 892 | 912 | 909 | 898 |
| The same with room for 64 bytes | 20,001 | 20,001 | 20,024 | 20,018 | 20,010 |
| `BufWriter` around a `File` | 448 | 448 | 458 to 473 | 467 | 459 |
| One `write_all` of a `String` | 1 | 1 | 20 to 65 | 18 | 19 |
| `writeln!` to a `File`, 1,000 rows | 68,136 | 85,685 | 68,161 | 85,704 | 68,147 |

* **A buffer around `Stdout` takes two writes for each 8 KiB**, in Rust too.
  `Stdout` holds back the start of an unfinished line and passes it on by
  itself. Around a `File` it takes one.
* **Without a buffer each piece of a row is a write.** Rattle gathers a number
  with options in one piece first, where Rust writes its padding one by one.
* **All calls** are those from the start of the process on Linux, and on a Mac
  those after the loader is done. On a Mac the calls beside the writes differed
  between runs of the same Rattle program for the two ways with a range. We
  don't know why. The writes never differed.

The Mac was at a load of 115 to 173, so nothing here is timed.

## What it checks

`check.py` works out every byte by itself, and rustc's program has to pass too.

| Part | What has to hold |
| --- | --- |
| Bytes | Integers of 8 to 128 bits in four bases, padded, signed and centred, and floats in five forms. The rows have the least and greatest integers, zeros of both signs, the least and greatest positive `f64`, infinity and NaN, and random bits. |
| Sizes of writes | Each line of `println!` and of a locked `Stdout` leaves with its line break. Text without one waits until the next piece doesn't fit in 1,024 bytes. A `BufWriter` does the same with 8,192. |
| Moments | The program stops at 17 places, and the check looks at what has arrived. It tries `flush`, a buffer that is full to the byte, a dropped buffer, text longer than the buffer, standard error in between, the end of `main` and `process::exit`. |
| Short writes | In every way, each write takes at most 7 bytes and every third ends with `EINTR`. No byte is lost or doubled. |
| Slow reader | A pipe that doesn't wait takes parts of writes and refuses others with `WouldBlock`. The program goes on with the same `BufWriter` and loses nothing. |
| Full file | A file may have 30,000 bytes. The system takes part of a write and refuses the rest. The program reports `FileTooLarge` and the right number of bytes left in the buffer, and the file has exactly the first 30,000. |
| Reader gone | A write reports `BrokenPipe`, and a `print!` ends the program with a message. |

If two shortest forms of a float are equally near, Rust and Rattle printed the
one further from zero in every row, where Python prints the even one. One such
float is 2328711105.23828125.

## How it counts

* **On a Mac** [insert.c](insert.c) is loaded into the program and stands
  before `write`, `pwrite` and `writev`. The number of all system calls is the
  kernel's own, which `task_info` gives. Each run first makes 1,000 known calls
  and requires that the kernel counted 1,000. It needs no administrator.
* **On Linux** [trace.c](trace.c) follows the program with `ptrace`.

The check also requires that the recorded writes add up to the bytes that came.

## What it found

macOS refuses to write more than 2^31 - 1 bytes at once with `EINVAL`, where
Linux takes 0x7ffff000 and the library goes on with the rest. The Mac runtime
passed the count on, so a `write_all` of more than 2 GiB would have failed.
[fs.h](../../rattle/compiler/backend/aarch64/macos/fs.h) now has Linux's limit
for `write`, `pwrite` and `pread`, and [replies](../replies/README.md) tests it.
A program that was linked with an older runtime has to be linked again.

## Where Rattle differs from Rust

* The message of a failed `print!` leaves out `(os error 32)`, and the program
  ends with `SIGILL` instead of status 101, as after any panic. On a Mac each
  such run leaves a crash report.
* A `BufWriter` around `Stdout` took 889 writes instead of 892, probably
  since a row comes to it in other pieces.

## Limits

One thread prints. No terminal is tried, and neither is a full disk. A signal
that interrupts a write is only simulated.

## Test the check

```sh
python3 -B macos/printing/test_check.py -v
```

It builds `guest.rs` with rustc and expects the check to pass, and then to find
each of 15 planted faults, such as a line that waits for the next ones, a short
write that is taken as whole and an error that is hidden. It needs no Rattle
compiler. We also linked a Rattle program with the runtime's own planted fault,
which loses the last byte of a write, and the check refused it.
