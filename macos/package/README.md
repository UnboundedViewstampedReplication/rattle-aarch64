# Packaging the native bootstrap

This directory contains packaging tools for the [experimental bootstrap](../bootstrap/README.md).
[Install the standalone preview](PREVIEW.md) from its pinned archive.
The package uses the baseline compiler and the
Darwin syscall shim. Neither has a correctness theorem. Compile trusted inputs only.

## Make a package on Apple Silicon

Use a native prefix produced by `macos/bootstrap/mac.py` and the matching Linux
handoff from the [bootstrap workflow](../../.github/workflows/mac-bootstrap.yml).
That workflow adds the source commit in `SOURCE`, the top-level `LICENSE` and
`NOTICE`, and the repository's license and notice files under `notices/`.
Use the same checkout for the launcher, Python driver and C runtime sources.

```sh
python3 -B macos/package/pack.py "$HOME/rattle-native" "$HOME/rattle-handoff" rattle.tar.gz
```

This creates a new archive and `rattle.tar.gz.sha256`. The archive contains the
native compiler, its 21 library files, the runtime and build scripts, examples,
notices, Linux bootstrap input hashes and a manifest of all payload files.
`BUILDINFO.json` records the source commit, local Git tree if available for that
commit, host OS, compiler and handoff digests, and CI run ID and attempt when
available. No signing key is used. Nothing is published by this command.

## Install offline

Use an Apple Silicon Mac with macOS 15 or later, Python 3.9+ and Xcode command line
tools. Bring the trusted standalone `install.py` and archive to that machine.
Obtain the expected SHA-256 through a trusted channel. A checksum delivered next
to an untrusted archive provides no evidence of who created it.

```sh
prefix="$HOME/.local/rattle-bootstrap"
python3 -IB install.py rattle.tar.gz "$prefix" --sha256 "$EXPECTED_SHA256"
"$prefix/bin/rattle-mac" "$prefix/examples/hello.rt" -o hello --run
"$prefix/bin/rattle-mac" "$prefix/examples/hello.crates" -o project --run
```

The installer uses no network, Git checkout or Docker. It requires a new
destination. It verifies the archive before unpacking and the internal checksums
and ad hoc signature before publishing the installation. Ad hoc signatures check
code integrity and do not establish developer identity or notarization.
The launcher resolves its own path, including when invoked through a symlink.
Use `rattle-mac --help` for assembly and cache options.

## Test the packaging path

Run `python3 -B macos/package/test_package.py` on Apple Silicon. The test compiles a
temporary signed Mach-O fixture that emulates the compiler's command interface,
then links and executes a hand-written assembly image from the relocated package.
A deliberately altered executable must fail Apple's signature verification.
These checks do not build a Rattle compiler. Validate a real package separately
by running both installed examples and checking their output against
`Hello from ARM64`.

## Generate a Homebrew tap formula

The proposed tap is `parasxos/homebrew-rattle`. These tools create local files.
They do not create a repository or a release. The following example assumes a
reviewed archive named `rattle.tar.gz` for the illustrative version `1.0.0`.

```sh
python3 -B macos/package/formula.py rattle.tar.gz --version 1.0.0 \
  --url https://github.com/parasxos/rattle-arm64/releases/download/v1.0.0/rattle.tar.gz \
  -o "$HOME/homebrew-rattle/Formula/rattle-arm64.rb"
```

The generator checks the archive's contents and Mach-O signature and pins the
archive hash in a new formula. It accepts a release URL only from this project's
repository and only for the same filename. Omit `--url` for local tests using a
`file://` URL. Never distribute a formula containing that local path. For upgrades
use a new numeric version and a new release asset. Generate the replacement in
a fresh directory and review it before updating the tap.

Once the release asset and tap have been published, the one-command install and
subsequent lifecycle commands on an Apple Silicon Mac with Homebrew are

```sh
brew install parasxos/rattle/rattle-arm64
brew test parasxos/rattle/rattle-arm64
brew update && brew upgrade parasxos/rattle/rattle-arm64
brew uninstall parasxos/rattle/rattle-arm64
```

Remove the tap itself with `brew untap parasxos/rattle` if no other formula uses
it. Homebrew links `rattle-mac` and `rattle-bootstrap`. The two bundled examples
are under `$(brew --prefix rattle-arm64)/libexec/examples`. The package needs
Python 3.9+ and Apple's command line tools for the system assembler and linker.

## Verify the lifecycle on macOS

Use the following commands at the repository root. Set `PREFIX` to the output of
`bootstrap/mac.py` and `HANDOFF` to the exact handoff consumed by that command.

```sh
RATTLE_TEST_HOMEBREW=1 python3 -B macos/package/test_package.py -v
python3 -B macos/package/lifecycle.py "$PREFIX" "$HANDOFF" --brew
```

The optional environment variable also exercises the generated formula's
`install` method using Homebrew itself and a Mach-O fixture. The second command
uses the supplied native compiler. It creates a fresh archive, copies the
standalone installer and installs outside the checkout. It compiles and runs
the source example, moves that installation aside, reinstalls from the same
archive and compiles and runs the manifest example. Each program must return zero and print exactly `Hello from ARM64`
followed by a newline with empty stderr.

With `--brew`, the script additionally copies the local Homebrew engine and
its already installed portable Ruby into a temporary directory. It checks the
isolated prefix, repository and Cellar before running Homebrew. It makes a local
tap backed by the local archive, installs version 0.1.0, runs `brew test`,
upgrades to 0.1.1 using the same bytes, reruns the tests and removes both
versions. This tests version selection and the linked commands without
requiring two different compiler builds. The host Homebrew installation is
left alone. The private engine is removed on exit. Its temporary parent
defaults to `RUNNER_TEMP` on GitHub Actions and the user's home otherwise.
Use a writable directory outside system temporary directories for this
parent. Homebrew requires that its build sandbox block modification of
`bin/brew`. Only scratch files, logs, the selected linker and caches use
the short system temporary path. A dynamically linked rustup LLD needs
the matching LLVM library next to its executable in the toolchain layout.

The runner must allow Homebrew to create a local Unix socket
and run its normal build sandbox. Homebrew may download the optional
`formula_test` Ruby dependencies for `brew test`.
Omit `--brew` to check offline installation and formula generation only.

For diagnostics on a machine that blocks Homebrew's local socket, use

```sh
python3 -B macos/package/formula_methods.py "$PREFIX" "$HANDOFF"
```

This requires a Homebrew installation with the formula test dependencies
already available. It runs the generated formula's install and test methods
with Homebrew's Ruby interpreter, links each version in turn with Homebrew's
`Keg` API and calls `brew uninstall --force` inside the disposable copy.
Before switching versions, `brew upgrade --dry-run` must select the expected
change without cloning `homebrew/core`. Both versions use the same compiler
bytes. These checks cannot certify the CLI install, upgrade, sandbox or bottle. CI must
still pass the separate `lifecycle.py --brew` and `bottle.py` checks.

On macOS 15, building a program also needs LLVM's Darwin LLD, available in
the stable Rust toolchain installed by rustup. See [linker selection](../README.md).

## Preview artifacts

A passing package step of the [native workflow](../../.github/workflows/mac-native.yml)
produces a temporary Actions artifact named `rattle-arm64-mac-COMMIT`.
Use the commit of the native workflow. Download requires GitHub sign-in.
The artifact contains the standalone installer, compiler archive, checksums,
revision and machine details in `BUILD.json`, the initial Linux compiler
digests and the Linux handoff inventory. The compiler source revision and
the revision of the runtime and packaging scripts may differ. The job
requires macOS 15.0 deployment metadata and exercises two offline installs
before it uploads the archive. Check the separate consumer jobs for actual
macOS and CPU models tested. Successful creation does not by itself
establish compatibility with every Apple Silicon chip.

In the extracted directory, check the hashes against the trusted job log
and run `shasum -a 256 -c SHA256SUMS`. Use the offline commands above
with `rattle-arm64.tar.gz` and an independently checked SHA-256. A separate
[local Homebrew bottle](BOTTLE.md) is available only if its install and
removal tests pass. Neither artifact is a permanent release. Both have a
30-day retention request and can expire earlier.
