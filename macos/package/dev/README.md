# Rattle for Apple Silicon

Use an Apple Silicon Mac with macOS Tahoe 26 or newer, Homebrew and
the Xcode Command Line Tools. Homebrew supplies Bash and Python.

```sh
brew install parasxos/tap/rattle-arm64
sample="$(brew --prefix rattle-arm64)/libexec/examples/hello.rt"
rattle-mac "$sample" -o "$(mktemp -d)/hello" --run
```

Look for `Hello from ARM64`. Run `brew list --versions rattle-arm64` to see which version you installed.

| Version | What the command above checks |
| --- | --- |
| [0.3.2](https://github.com/parasxos/rattle-arm64/blob/v0.3.2/macos/package/dev/README.md) | It builds and runs the example. Add `--prove` to check the program's intermediate representation (MIR). |
| 0.4.0 to 0.4.2 | It checks the MIR by default. Use `--unproved` to skip this check. |

The MIR verdict covers neither the Mac executable nor the runtime. Since 0.4.2 each Mac file that
`rattle-native` writes from a program is also [checked against the linked image](../../native/README.md#what-is-proved-of-the-written-file).
That is a separate statement, with its own limits.
[Run a crate's tests on Apple Silicon](../../../community/maraca/README.md)
with `rattle-mac test`, new in 0.4.2. It supports a single file, a
`.crates` project or a standalone Maraca binary starter. Tests exercise the
program without proof checking. Newer development kits also support
[local workspaces and dependency tests](WORKSPACE.md).

[Compare a Rust program with rustc](../../dialect/README.md) using
`rattle-mac compare-rust --unproved main.rs` in a development kit.

### Identify a development kit

Kits built from this checkout add `--version` to `rattle`, `rattle-mac`,
`rattle-mac test`, `rattle-live` and `rattle-trace`. The published 0.4.2
kit predates this option.

Run `rattle-mac --version --json` for the release (`version`), source
`commit`, `arch`, `minimum` macOS version, `sdk` selected by xcrun
(`null` if unavailable), installation `prefix` and `compiler` path.
A mismatch in the source record, packaged commands or the tools found
on `PATH` sets `mixed` to true, lists the `problems` and exits with status 2.

Run `rattle-mac --doctor` before your first build. In a development kit
it lists conflicting commands and prints one shell command to put this kit
first. Run it in the current terminal and try the doctor again. No shell
profile changes. Run the hello example above after `runtime_probe` passes.

The doctor exits with status 2 when the installation, shell architecture,
SDK or bundled library records need attention. It checks for missing
files. The build checks their contents. Its disk warning compares free space
in the temporary folder with the total unpacked size of the library records.
This is an estimate. A project can need more space. The regular linker and
runtime probe runs after these checks.

### Upgrade

The rest of this guide describes 0.4.2.

For an existing installation, use `brew upgrade parasxos/tap/rattle-arm64`.
The aliases in this tap are `rattle` and `rattle-macos`. Prefer the full
name when several taps provide Rattle. Run `brew test parasxos/tap/rattle-arm64`
to try the examples or `brew uninstall parasxos/tap/rattle-arm64` to remove it.

[Install and upgrade results](INSTALL-TEST.md) cover upgrades through 0.4.2 on macOS 27.3.
The deployment target is 26.0. GitHub's runner with macOS 26.7.3 passed the same install and upgrade for [0.4.0](https://github.com/parasxos/rattle-arm64/actions/runs/52718498826),
[0.4.1](https://github.com/parasxos/rattle-arm64/actions/runs/52887238669)
and [0.4.2](https://github.com/parasxos/rattle-arm64/actions/runs/53023321959).

The [0.2.0 base archive](https://github.com/parasxos/rattle-arm64/tree/413d91d2cd668ee17446b78d2d7be0aca1e7ccfa)
contains a bootstrap compiler, its 21 library files and a
[native single-file linker](../../native/README.md). A normal
`rattle-mac file.rt -o app --unproved` build needs neither Python nor external linking
tools, and no theorem covers it. Without `--unproved` a build checks proofs, as below. Use a .crates manifest for projects. Project builds use Python and
the same linker. `--quick` uses the Apple toolchain, and `--prove` uses the
same linker when the kit has it. All native code is experimental and unproved.
Use trusted code only. The binaries are ad hoc signed, without notarization.

[Start a live app and click through to source](live/README.md) with
`rattle-live` and `rattle-trace`. Saving a file may execute it.
For interactive operation you need a logged-in desktop session.

## A build checks proofs

`rattle-mac program.rt -o out` checks the program's MIR before writing `out`.
For Quick, choose `--quick --prove` or `--quick --unproved` explicitly.
A checked build rejects `--emit-asm`, `--apple-link`, `--cache` and assembly input. To link assembly, unchecked,
use `python3 -IB PREFIX/libexec/macos/cross.py FILE.s -o OUTPUT`.
If there are no matching library proof records, the default build exits with
status 2 without writing `out`. Install the records, add `--prove` to check the
libraries locally, or use `--unproved` to skip proof checking.
The one command that shows which compiler each form starts and when it stops, with stand-ins, is
`python3 -B test_default.py`.

## Hosted compiler

[Formula 0.4.2](https://github.com/parasxos/homebrew-tap/blob/0e910d7d09197437dfda7b296394e79f55ab779c/Formula/rattle-arm64.rb)
adds the [hosted resources](https://github.com/parasxos/rattle-arm64/tree/e6af3f25c846ddf4e9f119f27f555d14c67e5c03)
in the same installation. It includes the full `rattle` CLI, matching
library sources, 42 logic libraries and the proof driver. To try Quick
with the installed project, use a fresh output name.

```sh
rattle --help
project="$(brew --prefix rattle-arm64)/libexec/examples/hello.crates"
rattle-mac "$project" --quick --unproved -o ./quick --run
```

To run the [proof driver](host/README.md) explicitly on the installed example,
use the same command on 0.3.2 and later.

```sh
project="$(brew --prefix rattle-arm64)/libexec/examples/hello.crates"
rattle-mac "$project" --prove -o "$(mktemp -d)/checked" --run
```

It reports `Program MIR checked` and prints `Hello from ARM64`. Formula 0.4.2
installs the libraries' proof records, so only the program is checked. Without
matching records, checking the libraries can take many minutes and several GB of
memory. Since 0.3.2 the driver reads [project specifications and proof terms](host/README.md#project-specifications-and-proof-terms)
from each crate. Without proof files the driver uses the automatic tactic.
Since 0.3.1 the driver emits directly from the verified MIR. Earlier versions
could compile a changed imported module after the verdict.
Proof checks can take considerable time and disk space. Read the upstream exclusions
and the [current test record](../../evidence.tsv) before using it. A Mac
executable is outside the MIR theorem.

## Proof records

`python3 proofs.py PREFIX rattle-proofs-V.tar.xz`, on an installed kit, checks the libraries once
and packs the records, a second file of the release. It writes the archive only after a copy of the
kit at another place has installed it and taken every library record from it. The line in
`rattle-proofs-V.tar.xz.sha256` goes into the kit as `share/rattle/proofs.sha256`. The records stay
in `rattle-proofs-V.tar.xz.records` if a later step fails, and the same command goes on from them.
The records are reused only by the very compiler, checker, driver and libraries that made them, so
make them last.

`rattle-mac --install-proofs rattle-proofs-V.tar.xz` installs them. It fetches nothing. It refuses a
file that the kit's list doesn't name, records of another compiler or kit, an incomplete set and a
set older than the installed one, and then changes nothing. Each file of a record is kept as a zlib
stream, named `.z`: nothing is left out, a build inflates what it takes, and the digests are those
of the inflated files. `tap_formula.py --proofs FILE --proofs-url URL` writes a formula that
fetches and installs them, so that a brew user's plain command is checked from the first build. On 30
December 2026 Homebrew installed 0.4.0 with such a formula, and over 0.3.2, in a folder of its own from
local files. It changed none of the kit's 5,033 files, and the first plain build was a checked one.

Measured on an Apple M2 Max (12 cores, 64 GB) with macOS 27.3, all seven libraries, for 0.4.0 at a
load of about 7 and for 0.4.1 on a busy Mac:

| What | 0.4.0 | 0.4.1 |
|---|---|---|
| Making the records | 22 minutes (1,345 s) wall, 3,573 s CPU | 41 minutes (2,478 s) wall, 4,777 s CPU, at a load of 17 to 69 |
| Memory while making them | 8.5 GB in the largest process, and in all of them together (6.3 GB in an earlier run) | 7.2 GB in all of them together |
| The records as the compiler reads them | 2,989,838,559 bytes | 2,989,838,559 bytes |
| Download (`.tar.xz`, the records as they are) | 321,723,460 bytes | 321,723,144 bytes |
| Installed, compressed | 509,607,188 bytes | 509,604,171 bytes |
| `--install-proofs` | 43 s | 85 s, at a load of 46 |
| First checked build of hello from the installed records, empty user cache | 30 s | 89 s, at a load of 47 |

## Build the base archive

Use [the bootstrap procedure](../../rebuild/SEED.md) with
`RATTLE_MACOS_MIN=26.0`, `RATTLE_LINKER=lld` and
`MACOSX_DEPLOYMENT_TARGET=26.0`. Use a matching prefix and handoff.
From the repository root, prepare a new archive and test a relocated copy.

```sh
python3 -B macos/package/dev/bundle.py "$prefix" "$handoff" kit.tar.gz
mkdir unpacked
tar -xzf kit.tar.gz -C unpacked
(cd unpacked/rattle && shasum -a 256 -c SHA256SUMS)
python3 -IB macos/package/dev/live/smoke.py "$PWD/unpacked/rattle"
```

The [public formula](https://github.com/parasxos/homebrew-tap/blob/main/Formula/rattle-arm64.rb)
pins each archive by commit and SHA256. The installation checks the inner
manifest before running the tools.

## A new user's first hour

Before a release, `python3 -B macos/package/dev/first_hour.py KIT DIR --prove` runs the commands
of this page and of the front page on an installed kit, with an empty HOME, the kit and the system
alone and no network. `DIR` is a folder that doesn't exist yet. It fails when either page gets an
`sh` block that it doesn't know. `brew` itself is left to the
[tap check](../../../.github/workflows/mac-tap.yml).
