# A program inside a C host

`embed.py` makes a static library of an ordinary program of one file, with an installed kit. The host calls
the program in its own process and gets its status back.

```sh
python3 -B macos/embed/embed.py program.rt --kit PREFIX --name program -o out
clang host.c -Iout out/libprogram.a $(cat out/link-flags) -o host
```

`main` becomes a function of the library, and the host calls `bool try_program_run(uint8_t *status)`. The status
is what `main` returns, and 0 for a `main` without a result. The library is built as
[library/build.py](../library/README.md) builds one with `--contain`, so its limits hold here too.

## Check it

```sh
python3 -B macos/embed/check.py --kit PREFIX
```

A [C host](host.c) runs [runs.rt](runs.rt) in its own process: two calls return 3 and 4, the third panics and the
host goes on, and a fourth is refused. The host is then told to require a wrong status and has to fail, and a
file without `main` has to be refused. This is a test on one program, not a proof.

## Limits

- The kit has to be one that writes libraries. Release 0.3.2 is older.
- The program is one file. Its statics keep their values from one call to the next.
- A panic retires the library: every later call returns false. `std::process::exit` and a bad memory access end
  the host.
- The program is compiled with the baseline generator. No proof is checked, and no theorem covers a library.
