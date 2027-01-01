# Install the prebuilt archive with Homebrew

Use this route only when a validated build includes a `homebrew/` folder.
It targets Apple Silicon and the macOS version named by the bottle. You
need Homebrew, Python 3.9 or later and the Xcode command line tools. On
macOS 15 the linker also needs Darwin LLD from a stable rustup toolchain.
The baseline compiler builds unproved programs.

Use a trusted build. Compare the bottle SHA256 with the independent CI
log, then run `shasum -a 256 -c SHA256SUMS` inside the extracted
`homebrew/` directory. From that directory the installation command is

```sh
brew install ./rattle-arm64--*.bottle.tar.gz
```

The folder contains one bottle and `INSTALL.txt` gives the same command
with its exact filename. No published tap or repository checkout is
required. Homebrew links `rattle-mac` and `rattle-bootstrap`. To compile
a trusted example and then remove the compiler, use

```sh
rattle-mac "$(brew --prefix rattle-arm64)/libexec/examples/hello.rt" -o ./hello --unproved --run
brew uninstall rattle-arm64
```

Keep the original file if you want to reinstall. This local distribution
does not configure automatic upgrades. Existing installs of the same
formula or linked commands may conflict. Resolve those before installing.
An ad hoc signature and checksums alone do not authenticate the publisher.

## CI packaging

Run from the checkout after the [normal package validation](README.md).
The runner must have Homebrew with portable Ruby already installed and
permission to open a temporary local Unix socket and run the Homebrew
sandbox. Homebrew needs the `formula_test` and `bottle` groups of Ruby gems
for these commands and can download missing gems from RubyGems.
The following commands
use the original compiler prefix and matching handoff. Choose new output
paths and a numeric version appropriate to this build.

```sh
python3 -B macos/package/lifecycle.py "$PREFIX" "$HANDOFF" --brew
python3 -B macos/package/pack.py "$PREFIX" "$HANDOFF" "$ARTIFACT/rattle-arm64.tar.gz"
python3 -B macos/package/bottle.py "$ARTIFACT/rattle-arm64.tar.gz" \
  --version 0.1.0 -o "$ARTIFACT/homebrew"
```

Upload the entire `$ARTIFACT` directory. Keep the existing archive and
its `.sha256` sidecar intact. The Homebrew directory is a sibling of the
archive. Its bottle contains the package, its command line launcher and local
formula. Installation uses the local bottle path.

The producer runs `brew install --build-bottle`, `brew test` and
`brew bottle --no-rebuild` inside a disposable copy made by
`lifecycle.brew_copy`. Its tap reads the verified prebuilt archive through
a local file URL. A second disposable Homebrew starts without the tap or
producer cache. It installs the new file with the exact command printed
in `INSTALL.txt`. The test requires a bottle receipt, matching payload
hashes, a valid compiler signature, both launcher links and successful
compile and execution of the `.rt` and `.crates` examples. It then
uninstalls and checks for remaining links or kegs. Publication of the
directory waits until every step passes. No repository is created and
the host's Homebrew prefix, taps, cache and configuration are left alone.

For a separate fixture check run

```sh
RATTLE_TEST_HOMEBREW=1 python3 -B macos/package/test_bottle.py -v
```

This checks local file selection, checksums and Homebrew formula loading
and fetching. It trusts just the generated fixture formula within a
temporary copy. This control makes no claim that a real bottle was
created or installed.
