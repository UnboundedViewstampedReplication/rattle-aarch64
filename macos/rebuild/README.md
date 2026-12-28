# Rebuild the baseline compiler on Apple Silicon

This experiment targets the small [bootstrap command](../../rattle/compiler/cli/bootstrap/src/main.rt).
Two native builds start from a trusted [Linux handoff](../bootstrap/README.md).
The Mac builds need only the handed-off sources, an initial native compiler,
the build scripts and the Mac shim with Apple's command line tools. They do
not invoke Linux, Docker, Cargo, AnTT or another Rattle fork.

## Collect the inputs on Linux ARM64

After a successful `linux.sh` run, keep the same checkout and its generated
files under `rattle/build`. Before transferring the handoff run

```sh
python3 -B macos/rebuild/inputs.py "$HOME/rattle-handoff"
```

This reuses Bash 5 and the original [bootstrap steps](../../rattle/bootstrap/steps.sh)
to record the AArch64 overlays, crate names, source roots and ordered dependency
lists. It copies each bootstrap crate's source directory, materializing internal
file and directory symlinks. The generated table listings and compiler source hash
are required. The new `rebuild/manifest.json` includes the digests of the source
files and the original handoff manifest, alongside the full CLI's label list.

Transfer the entire handoff, including `rebuild/`, and check the new manifest
against the digest printed on Linux using a trusted channel. The original
`SHA256SUMS` covers the original handoff only. The inputs and executables
must be trusted. Checksums cannot establish authorship.

## Run the two native passes

Use the same revision and the same Mac toolchain as the initial installation.
After `bootstrap/mac.py` has created the prefix, run

```sh
shasum -a 256 "$HOME/rattle-handoff/rebuild/manifest.json"
python3 -B macos/rebuild/native.py "$HOME/rattle-native" "$HOME/rattle-handoff" "$HOME/rattle-rebuilt"
```

Each pass compiles from scratch in a new directory. Each crate has three steps,
`interface`, `codegen-interface` and `object --baseline`. The link uses
`--unproved --target aarch64-macos` and the Linux script's bytewise object
filename order. The Mac assembler and linker produce an ad hoc signed executable.

1. The initial compiler rebuilds the bootstrap from source. Its assembly and all
   21 standard library files must match the Linux inputs. The signed executable
   must match the locally linked initial compiler byte for byte.
2. That rebuilt compiler repeats the entire build. The driver compares every
   intermediate, the assembly and the signed executable between the two native
   passes using SHA-256. It strips no headers, IDs or signatures.
3. The second compiler and its own rebuilt library must reproduce the original
   example assembly and run the example with the expected output and exit status.

Only a successful run installs a new prefix at the destination, including
`comparison.json` with the two sets of digests. Allow space for both complete
sets of intermediates and assembly images during the run. The two passes
run sequentially, with one compiler process at a time.

## Interpreting a result

The AArch64 graph in this revision resolves to 81 bootstrap crates and 218
full CLI crates, with 80 labels shared. The script prints the actual counts
for each captured revision. The two passes compare 243 bootstrap intermediates
at those counts. The bootstrap has its own main program. The full command adds
the hosted proof engine and optimizing paths, among other crates. This experiment
cannot establish full CLI reproducibility, native proof checking or a theorem
about generated code.

`python3 -B macos/rebuild/test_rebuild.py -v` checks the driver with a small
substitute dependency graph and compiler. On Apple Silicon it also assembles
and signs an independent fixture twice and compares the binaries. A passing
unit test does not establish that the real compiler can rebuild itself.
