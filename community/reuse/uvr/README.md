# Run the UVR comparison twice

[Simon Massey asked](https://github.com/UnboundedViewstampedReplication/uvr-core/issues/251)
how to repeat a Rust and Rattle comparison in Lima without rebuilding both libraries.
At `bc4a19a` we got **6.855 s to build and test, 0.115 s to replay** on ARM64 Linux.
Both times, all eight comparisons and 17 Rattle tests passed. The local compiler matched
the Preview 3 digest. [Measurements and limits](RUN.md).

## Already have both libraries?

Seven of the eight comparisons failed here with the original Python driver.
Its [accept frame](https://github.com/UnboundedViewstampedReplication/uvr-core/blob/bc4a19a4625fec41d90e47ee6267e62730a24bd3/rattle/comparison-arm64/test_comparison.py#L266-L270)
has 32 bytes. [The handler](https://github.com/UnboundedViewstampedReplication/uvr-core/blob/bc4a19a4625fec41d90e47ee6267e62730a24bd3/rattle/examples/uvr-core/src/lib.rt#L2698-L2715)
reads 40. [This patch](client-abi.patch) updates only the Rattle side of the Python
driver. The Rust driver and all eight scenarios stay byte for byte the same.

### From the Mac

If [UVR's build](https://github.com/UnboundedViewstampedReplication/uvr-core/blob/bc4a19a4625fec41d90e47ee6267e62730a24bd3/rattle/comparison-arm64/run.sh)
left both trusted libraries in `~/rattle-comparison-arm64` inside the running
`rattle` Lima instance, run this from the root of this port on the Mac.

```sh
bash community/reuse/uvr/lima-trial.sh
```

The [script](lima-trial.sh) checks the UVR revision, dependency pin and
original comparison driver. It sends the patch over standard input,
copies both libraries into a temporary directory, prints their hashes
and runs 8 comparisons and 17 tests there. No guest clone or rebuild
is needed. The separate compiler checkout's HEAD cannot establish
which compiler produced an existing library.

On 31 December the guest code passed both suites in 0.437 s on ARM64
Linux with Preview 3 and Rust 1.99.0 nightly. We used Docker in place
of Lima for transport. This excludes the library builds. The actual
Lima and Preview 1 run remains unverified.

### Inside the guest

For a quick trial in the [existing Lima checkout](https://github.com/UnboundedViewstampedReplication/uvr-core/blob/bc4a19a4625fec41d90e47ee6267e62730a24bd3/rattle/comparison-arm64/run.sh),
use libraries built from that commit. Run inside the VM, with this port cloned
at `$HOME/rattle-arm64`. This changes only a temporary file.

```sh
set -eu
tools="$HOME/rattle-arm64/community/reuse/uvr"
app="$HOME/rattle-comparison-arm64"
(
    trial=$(mktemp -d)
    trap 'rm -rf "$trial"' EXIT
    cd "$trial"
    git -C "$app" archive HEAD rattle/comparison-arm64/test_comparison.py | tar -xf -
    git apply "$tools/client-abi.patch"
    python3 -IB rattle/comparison-arm64/test_comparison.py "$app"
)
```

To keep the change, review and apply the patch in UVR with
`git apply "$tools/client-abi.patch"`. It includes no changes to either implementation.
The two original commits below also work without editing the checkout.

## Build once per UVR commit

Use a full clone of [this port](https://github.com/parasxos/rattle-arm64) and
[UVR's rattle branch](https://github.com/UnboundedViewstampedReplication/uvr-core/tree/rattle).
Run on trusted ARM64 Linux with 4 KiB pages, LSE atomics, Git, Bash, GCC, GNU tools,
Python 3 and UVR's Rust 1.96.0. Use the same environment for build and replay.

With a [locally built Preview 3](../README.md#reuse-one-compiler-across-application-changes)
and its notices in `$HOME/.cache/rattle/5543430c9a63f867156b78238e620887442085f1`,
run this command twice in Lima using the variables above.

```sh
cache="$HOME/.cache/rattle/5543430c9a63f867156b78238e620887442085f1"
time bash "$tools/compare.sh" --preview3 "$app" "$cache"
```

The first call builds both libraries from committed UVR sources and tests them before
saving the pair. The second runs the same tests without invoking either compiler.
A new UVR commit gets a new directory. Local edits are ignored. The key includes the
compiler commit, compiler SHA-256 and full UVR commit under `$XDG_CACHE_HOME/uvr-arm64`
(default `~/.cache/uvr-arm64`). A mismatched pair stops the run. Use a fresh cache
directory after changing the build environment.

The helper prints when it applies the patch to a temporary copy of the exact old driver
on `9858967` and `bc4a19a`. On a new commit with that same stale driver it stops.
Apply and commit the driver change before using the workflow. A corrected driver runs as is.

## Keep UVR's Preview 1 pin

The default path checks the `d2b5618` gitlink. Use a trusted full build from that
revision and its notices. Set `PREVIEW1_SHA256` from a separately reviewed build
record. A stage 0 smoke test does not supply this digest.

```sh
: "${PREVIEW1_SHA256:?set the reviewed compiler digest}"
export PREVIEW1_SHA256
bash "$tools/compare.sh" "$app" "$HOME/rattle-aarch64/rattle/build"
```

If a cache needs seeding, follow the [bootstrap prerequisites](https://github.com/parasxos/rattle-arm64/blob/d2b5618580957cf53fb0bb60079857e06c39df39/ARM64.md#build-the-compiler-and-run-hello).
Allow several hours, 32 GiB RAM and about 100 GB free.
`bash "$tools/seed.sh" "$HOME/uvr-compiler"` builds Preview 1 in a fresh directory
and prints its digest for review. Point the comparison at that new folder.
Add `--preview3` before the directory for Preview 3. Both options keep the
compiler local. The Preview 1 path and full bootstrap still need a native trial.

## CI, Lima and the merge check

[uvr-arm64.yml](uvr-arm64.yml) is a template for UVR. It has no effect in this repository.
Only enable it if the project wants the two application libraries available as workflow
artifacts. Review the upload and runner access first.

1. Provision an isolated, disposable ARM64 Linux runner restricted to the trusted UVR workflow.
   Label it `uvr`. Mount a reviewed full checkout of the port at `/opt/rattle-arm64`
   and a trusted local Preview 1 cache at `/opt/rattle-cache`, both read only.
   Set the repository variable `PREVIEW1_SHA256` separately.
2. In UVR, include the driver fix and place the template at `.github/workflows/uvr-arm64.yml`.
   It accepts the named maintainer's pushes to `rattle`. Manual dispatch also needs the
   workflow on the default branch. The upload keeps the pair, checksums and notices
   for three days. No compiler, proof files or credentials go into it.
3. On the same UVR commit inside Lima, set the reviewed digest as above, then run
   `bash "$tools/download.sh" "$app" "$RUN_ID"` with the successful GitHub Actions run ID.
   This needs `gh` with read access. Use only a trusted run. File hashes detect mixups.
4. Keep a separate required proof job for the exact proposed merge commit.
   From a clean checkout run `bash "$tools/prove.sh" "$app" "$HOME/rattle-arm64"`.
   It bootstraps the compiler from the gitlink, uses a fresh Bazel output tree and
   checks the UVR crate and its test theorem. It never uses the downloaded pair.
   Keep the existing proof requirements in force until that job has run successfully.

The comparison uses `--unproved` for the C ABI join. The fresh crate check cannot
establish correctness of the linked shared libraries. Neither the hosted workflow
nor the fresh proof job ran in our local trial.

[UVR license](UVR-LICENSE) · [Measured runs](RUN.md) · [Compiler cache](../)
