# The compiler's test programs on a Mac

[run.py](run.py) runs every program of [rattle/tests](../../rattle/tests) that has a run test with
the baseline, Quick and O3 generators, natively on Apple Silicon, and requires the status and the
output that the test expects. The list is read from the BUILD files ([programs.py](programs.py)):
every `program_test` and `joined_test`. A report counts each program once per generator as pass,
fail, skip or not run, and fails if those don't add up to the list.

```sh
python3 -B macos/suite/run.py libraries --kit PREFIX --into LIBS
python3 -B macos/suite/run.py run --kit PREFIX --libraries LIBS --results results.jsonl
python3 -B macos/suite/run.py report --libraries LIBS --results results.jsonl --write report.txt
```

`run` skips what the file already has, and `--shard I/N` splits the list. It builds with the kit's
`rattle-host` for ARM64 Linux, unproved, and links with [the native linker](../native/build.sh).
The standard library is compiled once for each generator.

## Results

[results-m2.txt](results-m2.txt), M2 Max, macOS 27.3, programs at 740554b35, with every failure
and skip by name.

| Generator | Pass | Fail | Skip | Not run | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 871 | 15 | 82 | 0 | 968 |
| Quick | 870 | 16 | 82 | 0 | 968 |
| O3 | 870 | 16 | 82 | 0 | 968 |

870 programs pass with all three. In the programs' own crates Quick left 493 functions of 90
programs to the baseline and O3 66 of 16; the compiled standard library has 299 and 458 more.

The failures are Mac differences or gaps, not looked into one by one: Linux system calls that the
runtime doesn't answer (54, 77, 115, 167), calls that answer differently (vectored writes with
`DSYNC`, datagram messages, socket options, extensions, paths that aren't UTF-8), stack overflows
that don't happen under `ulimit -s 512`, one image too large for the linker, and outputs that
differ.

Most skips call C or Rust, which needs a Linux toolchain, or ask `ulimit` for what macOS refuses.

## Limits

One Mac and one run. Failures of a first pass were run again after corrections to this runner, and
one, `library/net:empty` with Quick, passed the second time, so it isn't dependable. Only run
tests are counted: tests of proofs, compile errors and interpreted MIR aren't programs here. Flags
that the runner doesn't know could change a result; it passes on crate names, features, editions,
debug assertions and the three size options.
