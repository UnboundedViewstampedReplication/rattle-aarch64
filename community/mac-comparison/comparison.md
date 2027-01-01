# Build the same project twice

Both builds may print `10`. Look at the proof row before deciding what
that tells you. The Rattle ARM64 driver can check the program's MIR before
it runs. MPE's plain route builds without that check.

Use Python 3.11 or newer. From this directory, set `OUR` and `MPE` to the
absolute paths of the two `rattle-mac` commands in the [pinned kits](pins.json).
Start with the two crates in [app.crates](fixtures/app.crates).

```sh
python3 -B compare.py --ours "$OUR" --mpe "$MPE"
python3 -B compare.py --ours "$OUR" --mpe "$MPE" --prove
```

Append a trusted project's path, such as `~/my-app/app.crates`, to use
it instead. The [import preview](import.md) explains the accepted rows.
The comparison copies the entire project folder except Git data into two
different temporary directories. It leaves the manifest unchanged, puts
each driver's directory first on its own PATH and runs each output there.
The tools and programs run as you and can access your files. Their caches
can persist between runs.

The default fixture is checked against its frozen hashes. The tool rejects
two names for the same driver file. You choose the kits. It does not
verify their versions. The generator row names the documented baseline
for these two releases with these flags. See the [Mac driver](../../macos/package/dev/README.md)
and [MPE guide](https://github.com/punnerud/rattle-mpe/blob/c676bd1a9c7bed3dc210485ce60e24fa589e6dcb/rattle/tools/rattle-mac/README.md).
Build time includes driver startup and cache use. A single pair of runs
does not measure relative speed.

The proof row uses the driver's MIR confirmation, a successful MPE proof
phase or the documented meaning of its plain route. A missing confirmation
stays unconfirmed. A failed proof step can indicate a missing source file.
Only a diagnostic about a contract supports a claim that the contract
was rejected. Neither row claims a theorem about a Mac executable.

Use `--json` for both build logs and program outputs. Save the report outside
the project. The tool compares program stdout and stderr byte for byte
using their digests and compares the exit codes separately from proof
status. Exit 0 requires identical outputs and two successful programs.
With `--prove` it also requires both proof confirmations. Exit 1 means
a mismatch or an incomplete trial. Exit 2 means invalid inputs.

`python3 -B test_compare.py` runs the protocol tests with stand-in drivers.
