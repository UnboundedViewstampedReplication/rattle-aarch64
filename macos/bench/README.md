# Apple Silicon sieve comparison

Measure one specific workload on a single Mac. The programs count primes up to
and including a decimal limit, then print the count and sum. Rust and Rattle
compile the same [source](src/sieve.rs). A [Rattle entry point](src/main.rt)
uses the [Rust dialect](../../rattle/tests/dialect/README.md).
The [Blood version](blood/main.blood) uses the same byte array, starts crossing
off at each prime's square and makes the same final pass. This workload does
not measure compiler speed, proofs or general application performance.

## Run

Use Apple Silicon, macOS 15 or newer, native arm64 Python, Xcode command line
tools and rustc with Rust 2024 support. Run from the repository root with a new
report path. The following commands need no Rattle compiler.

```sh
python3 -B macos/bench/test_bench.py
python3 -B macos/bench/bench.py --rust-only -o rust-control.json
python3 -B macos/bench/bench.py --rust-blood --fetch-blood -o two-controls.json
```

For all three programs, use either a [native bootstrap](../bootstrap/README.md)
or a local Linux ARM64 Docker image containing this repository's compiler.
The [cross driver](../cross.py) uses a local image ID with networking disabled.
Supply `--compiler /absolute/path` if the executable in the image is not on PATH.

```sh
python3 -B macos/bench/bench.py --native "$HOME/rattle-native" --fetch-blood -o baseline.json
python3 -B macos/bench/bench.py --image MY_IMAGE --fetch-blood -o optimized.json
```

Omit `--fetch-blood` for Rust and Rattle only. The optional Blood comparator
is the standalone [anomalyco/blood language](https://github.com/anomalyco/blood/tree/v0.0.25).
The [published release](https://github.com/anomalyco/blood/releases/tag/v0.0.25)
identifies commit `427981f4d5a53da52eaa1f70b75170bd23c2de46`.
The harness checks SHA-256
`d480f13c805a11a829297fd5dcc9cb0cef71fbcbbacae87725dd3edaabdbe566`
before extracting the [Mac ARM64 archive](https://github.com/anomalyco/blood/releases/download/v0.0.25/blood-0.0.25-macos-arm64.tar.gz).
For offline use replace `--fetch-blood` with `--blood-archive PATH` to that exact
archive. The compiler, bundled standard library and build cache live in a
temporary directory. No global installation is needed.

## Method and limits

| Configuration | Rust | Rattle | Blood |
| --- | --- | --- | --- |
| Optimized | opt-level=3 | -O3 | --release |
| Baseline | opt-level=0 | --baseline | --dev |

The native bootstrap always selects baseline. Use `--baseline` to request it
with the other modes. These are compiler settings, with different optimizers,
runtime libraries and defaults. Rust uses overflow checks and panic=abort.
Rattle builds are unproved. Each output must be a thin arm64 executable.

Before compiling, the harness copies the four input files to a private
directory. Rust and Rattle read the same copy of `sieve.rs`. The Blood build
uses a separate working copy of the snapshot's Blood project. The JSON
records the four initial file hashes, including inputs for any controls
omitted from this run. Changes to the private snapshot detected after
compilation or timing prevent report publication.

The harness first checks small inputs, square boundaries and the requested
limit with an independent Python sieve storing odd candidates only. At the
default limit of 4,000,000 the expected answer is `283146 544501644261`.
A timeout, unexpected stderr, wrong output or failed exit rejects the run.
No partial report is published.

Each timed run starts a fresh process. Times include process startup, argument
parsing, allocation, computation and output. Compilation, reference calculation
and checking are outside the timer. Each of seven cycles rotates the order so
each program occupies each position once. JSON includes raw samples in order,
median, median absolute deviation, executable sizes, digests and compiler details.
Use `--cycles N` and `--limit N` to vary the workload. Avoid other heavy jobs
and report machine model, power settings and load when sharing results.
The harness does not pin cores or control thermal state. Never combine times
from different machines or use a control run to claim a three-way result.
