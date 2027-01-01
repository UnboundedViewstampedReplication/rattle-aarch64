# Move Rattle 0.4.2 to an offline Mac

Use a native Apple Silicon shell on macOS 26 or newer. Install Xcode
Command Line Tools before going offline. The receiving Mac uses Apple's
Python 3.9 or newer. Allow 2 GB for the archive and extracted kit, plus
space to build your programs.

## On the Mac with the 0.4.2 Homebrew installation

From this checkout in `macos/package/offline`, run

```sh
/usr/bin/python3 -IB kit.py pack "$(brew --prefix rattle-arm64)/libexec" rattle.zip
```

Take `kit.py` and `rattle.zip` to the other Mac. Keep the printed SHA256
separately. The archive contains the compilers, standard library, proof
records, test runner, live tools, notices and checksums from
[0.4.2](https://github.com/parasxos/rattle-arm64/releases/tag/v0.4.2),
the two crate test example and two offline launchers. The export omits
Homebrew's links to its own Bash and Python.

## On the offline Mac

Set `SHA` to the 64 characters printed by the first command. Pick a new
folder. Installation checks the archive and a pinned inventory of all
8,244 files, including their executable bits, before creating that folder.

```sh
kit="$HOME/My Rattle"
/usr/bin/python3 -IB kit.py install rattle.zip "$SHA" "$kit"
"$kit/rattle-mac" "$kit/examples/hello.crates" --prove -o hello
./hello
"$kit/rattle-mac" test "$kit/test/app.crates"
"$kit/bin/rattle-live" --prefix
"$kit/bin/rattle-trace" --help
/usr/bin/python3 -IB kit.py verify "$kit"
```

Use the top level `rattle-mac` launcher. On Python 3.9 it supplies the
streaming SHA256 helper that the release driver expects from Python
3.11. The original source files stay intact. The test command accepts
`.rt` and `.crates` here. Maraca projects need a TOML reader in Python
3.11 or newer. Remove the installation by deleting its folder.

## What was checked

On 1 January 2027 the Mac trial ran under macOS 27.3 with Apple Python
3.9.6, a fresh home and reads of Homebrew and the source tree denied.
Network access was denied during installation and use. The checked
build reused the seven packed library proofs, checked the program MIR
and printed `Hello from ARM64`. No Mac process theorem covers the
executable. The separate unproved test passed `app::sum_of_squares`.
The live tool returned the installation prefix and trace showed its
help. This trial did not open a GUI. Both a bad archive checksum and a
changed installed test were refused.

To repeat the trial on one Mac with `sandbox-exec` available, run

```sh
./check.sh "$(brew --prefix rattle-arm64)/libexec"
```
