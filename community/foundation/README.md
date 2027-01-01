# Did the Mac print the same thing as Linux?

The [Foundation maintainer](https://github.com/rattle-foundation/rattle/issues/794#issuecomment-8231674267)
asked to compare the entire output of three programs from the same revisions.
This tool checks recordings. It does not build the programs or check proofs.

On each machine, start with an empty directory. Save the exact commit of the
example including its vendored sources, and the raw stdout of a successful run.
For instance, from a clean checkout containing a built `utf8_scan`:

```sh
mkdir -p captures
./utf8_scan > captures/utf8_scan.tmp &&
  git rev-parse HEAD > captures/utf8_scan.commit &&
  mv captures/utf8_scan.tmp captures/utf8_scan.stdout
```

Repeat for `lease` and `checkpoint` with their own executable paths and source
commits. Stop on any build or run failure and keep stderr separate. Copy the
two directories as `linux` and `mac`. From this repository's root run

```sh
python3 -B community/foundation/compare_stdout.py linux mac
```

The first difference is reported at a zero based byte offset. A missing final
newline counts. Matching files say nothing about how they were produced.
Keep the toolchain versions and build commands with the report.

To test the comparison with synthetic data use
`python3 -B community/foundation/test_compare_stdout.py`.

## More Foundation comparisons

[Time shuffled frees on ARM64 Linux](heap/README.md) · [Compare the server on ARM64 and x86](server/README.md)
