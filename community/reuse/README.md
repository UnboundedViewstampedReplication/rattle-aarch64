# Reuse one compiler across application changes

[Compare UVR’s Rust and Rattle libraries, then replay them in Lima](uvr/).
On ARM64 Linux the first call took 6.855 s with a cached Preview 3 compiler.
The next took 0.115 s for the same eight comparisons and 17 Rattle tests.

On ARM64 Linux, build [Preview 3](https://github.com/parasxos/rattle-arm64/releases/tag/v0.1.0-arm64-preview.3)
once, then restore just the compiler and notices for each new application
revision. This is a local cache for projects like [UVR](https://github.com/UnboundedViewstampedReplication/uvr-core/issues/251).
UVR's existing pin is different. This recipe does not change it.
[Try two UVR revisions](#try-two-uvr-revisions) with one restored compiler.

Start at the repository root with the [Linux prerequisites](../../ARM64.md#build-the-compiler-and-run-hello),
including the pinned Rust toolchain. Use a trusted cache outside the checkout.
The current notice collector uses the same lockfile for each license lookup.
Copy it after bootstrap because a dependency in Preview 3 has since been
withdrawn from fresh dependency resolution.

```sh
set -eu
pin=5543430c9a63f867156b78238e620887442085f1
cache="$HOME/.cache/rattle/$pin"
git worktree add --detach ../compiler "$pin"
(cd ../compiler/rattle && ./bootstrap.sh)
cp rattle/bootstrap/notices.sh ../compiler/rattle/bootstrap/locked-notices.sh
(cd ../compiler/rattle && bash bootstrap/locked-notices.sh)
mkdir -p "$(dirname "$cache")"
mkdir "$cache"
cp -R ../compiler/rattle/build/rattle ../compiler/rattle/build/notices "$cache/"
```

For each run, use a new directory. The helper requires the exact source
commit and checks the copied executable against the SHA-256 published in
the release. A missing file, changed digest or dirty checkout stops the job.

```sh
set -eu
pin=5543430c9a63f867156b78238e620887442085f1
run=$(mktemp -d)
git worktree add --detach "$run/source" "$pin"
bash community/reuse/restore.sh "$HOME/.cache/rattle/$pin" "$run/source"
(cd "$run/source/rattle" && bazel run //tests/programs/hello:hello)
```

Add your application to the restored checkout **after** the check. Keep its
artifacts keyed by application commit and compiler digest. Before merging,
build the proofs again from the exact application revision. No proof results
are restored here, and a passing C ABI comparison is an execution test.

## Try two UVR revisions

On ARM64 Linux, all 17 of [UVR's Python tests](https://github.com/UnboundedViewstampedReplication/uvr-core/blob/bc4a19a4625fec41d90e47ee6267e62730a24bd3/rattle/examples/uvr-core/test_uvr_core.py)
passed on each of two consecutive revisions of the `rattle` branch.
We restored Preview 3 once and built the seven library crates once.
The same tests exercised two different builds of the Rattle core through its C ABI.

| UVR commit | SHA-256 of the shared library on this run |
| --- | --- |
| [9858967](https://github.com/UnboundedViewstampedReplication/uvr-core/commit/98589671d5661ccb28b065bcd847b5954f8e9209) | `6b2e12585c1d785a836abb419801c4a9a4b1bbac6b6055fda5e6fb0872adb5b2` |
| [bc4a19a](https://github.com/UnboundedViewstampedReplication/uvr-core/commit/bc4a19a4625fec41d90e47ee6267e62730a24bd3) | `c5a77b22298620b89e90013542ffed5cc83a07a7de1c485bf2a3363a86e56880` |

After the Preview 3 restore above, keep `$run` and use a C compiler and
Python 3. We used GCC 13.3, GNU ld 2.42, glibc 2.39 and Python 3.12.3.
The library digests can vary with the linker.

```sh
set -eu
for rev in 98589671d5661ccb28b065bcd847b5954f8e9209 bc4a19a4625fec41d90e47ee6267e62730a24bd3; do
    mkdir "$run/$rev"
    curl -fsSL "https://codeload.github.com/UnboundedViewstampedReplication/uvr-core/tar.gz/$rev" \
        -o "$run/$rev.tar.gz"
    tar -xzf "$run/$rev.tar.gz" --strip-components=1 -C "$run/$rev" \
        "uvr-core-$rev/rattle/examples/uvr-core"
done
bash community/reuse/uvr.sh "$run/source" "$run"
```

[uvr.sh](uvr.sh) checks the compiler, source and test digests before
building. It links with `--unproved`, runs each suite in a separate Python
process and removes its temporary builds. We did not run Bazel, check
proofs or compare with the Rust core.

## Keep the Preview 1 pin

[UVR's comparison script](https://github.com/UnboundedViewstampedReplication/uvr-core/blob/bc4a19a4625fec41d90e47ee6267e62730a24bd3/rattle/comparison-arm64/run.sh)
builds `//examples/uvr-core:uvr_core_lib` with Bazel. The [Preview 1 rule](https://github.com/parasxos/rattle-arm64/blob/d2b5618580957cf53fb0bb60079857e06c39df39/rattle/BUILD.bazel#L5-L12)
expects `rattle/build/rattle`. To keep that revision, build the cache above
with the pin below instead. Keep the step that copies the current notice
collector. Preview 1's original collector hardcodes x86. Use
`RATTLE_MUSL=aarch64-unknown-linux-musl` for the ARM64 build and notices.

Record the lowercase SHA-256 printed by your trusted Preview 1 bootstrap
in the project's reviewed CI configuration as `PREVIEW1_SHA256`. Never
read the expected hash from the cache. Restore before copying in the app.

```sh
set -eu
pin=d2b5618580957cf53fb0bb60079857e06c39df39
run=$(mktemp -d)
git worktree add --detach "$run/source" "$pin"
bash community/reuse/restore.sh --preview1-sha256 "${PREVIEW1_SHA256:?}" \
    "$HOME/.cache/rattle/$pin" "$run/source"
```

This option accepts only that Preview 1 commit. Preview 3 always uses the
published digest. The example describes a possible integration. We have
not run UVR's comparison suite with it.
