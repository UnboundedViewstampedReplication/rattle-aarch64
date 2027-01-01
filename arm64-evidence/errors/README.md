# Compile-fail diagnostics on both ARM64 hosts

Rattle has 444 tests whose source the compiler has to refuse with an exact
report (`errors_test` in the BUILD.bazel files). [check.py](check.py) runs
all of them without Bazel, on an Apple Silicon Mac or on ARM64 Linux.

## Results

On 27 December 2026, on an Apple M2 Max:

| Host | Compiler | Refused with the expected report | Reports that differ from the Mac's |
| --- | --- | ---: | ---: |
| macOS 27.3 | full | 444 of 444 | |
| macOS 27.3 | small | 444 of 444 | 0 |
| Linux 7.0.14 | small | 444 of 444 | 0 |

No run crashed, wrote a file or printed to stdout.

The 444 reports hold 1,818 errors at 2,018 places. Rattle's errors have no
codes, so a message without the names in it counts as an error's class.
There are 350 of them.

"Small" is `compiler/cli/bootstrap`: the front end and the baseline
generator, with no optimizer and no prover. [compilers.py](compilers.py) links
the Mac's and Linux's from one set of objects. "Full" is the `rattle`
command. All are from the `rattle/` tree 77c423930871. From there to c730f6c65,
main changed the back end, the link step and the Mac runtime, but none of
these tests, the library or the front end. [results.json](results.json) has the
digests.

## What passes

A test passes only if the compiler exits with 1, its report equals the
expected file byte for byte, stdout is empty, and no file is left, neither at
`--output` nor beside it. Each of these is a fault of its own kind:

| Kind | What happened |
| --- | --- |
| `crash` | A signal ended the compiler, whatever it had printed |
| `timeout`, `status` | It took over 300 seconds, or exited with another status |
| `accepted` | It exited with 0 |
| `wrote`, `stdout` | It left a file or printed to stdout |
| `class` | An error has another message, or one is missing or extra |
| `location` | An error or a note has another file, line, column, source line or width |
| `report`, `text` | The text is no whole report, or differs only in its layout |

Three more checks:

- **Moved source.** Each test runs again with one more line before its
  source. Every place in that file then has to be one line lower, so a
  compiler can't pass with recorded places. Two errors name the whole file and
  stay at 1:1.
- **Expected files.** `check.py list` compares each place in the expected
  reports with the source, without a compiler. All 2,018 show the line that
  they name.
- **A good source.** One without an error has to be accepted and leave an
  object, so "no file" isn't a check that always holds.

[test_check.py](test_check.py) plants 15 faults with a stand-in for the
compiler, and check.py names each. A real crash is told apart too: on Linux,
with `ulimit -s 64` for the `object` step, SIGTRAP ended the small compiler in the 443
tests that use this step, and check.py called each a `crash`.

## Run it

```sh
python3 -B arm64-evidence/errors/check.py list
python3 -B arm64-evidence/errors/check.py run COMPILER OUT
python3 -B arm64-evidence/errors/check.py same OUT1/results.json OUT2/results.json
```

COMPILER is a full or a small compiler for the machine that runs it. OUT is a new
folder, which gets every report. A run took 7 to
13 minutes on a busy M2 Max.

## What it does not show

- On Linux only the small compiler ran. The tests use two steps, `object
  --baseline` and `interface`, and the full command runs the same code for
  them. On the Mac both gave the same reports.
- Linux was a container on the same Mac, with kernel 7.0.14.
- Two expected files are not used: the one of `target.rt` for x86-64, and
  `tests/runner/captures.stderr`, which belongs to the test of the test runner.
- Shell scripts that look for one message while they test options, limits or
  proofs (as in `tests/config` and `tests/prover`) are not part of this suite.
- The output path is a file in an empty folder, where Bazel's rule has
  `/dev/null`. The other words are the rule's.
- It is a test. No theorem covers these compilers.
