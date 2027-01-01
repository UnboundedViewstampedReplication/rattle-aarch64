# Recovering source inputs for an older handoff

The first Linux workflow saved compiler assembly and the standard library.
It omitted the generated source inputs for a [native rebuild](README.md).
Use [regenerate.sh](regenerate.sh) on a trusted Linux ARM64 host to recover
the missing inputs without rebuilding the first compiler. Newer handoffs
that already include `rebuild/manifest.json` can go straight to
`macos/rebuild/native.py`.

## Prepare before the original handoff arrives

Use a checkout containing this script. Set `repo` to a local repository
that has the exact old Git commit object. It can be a separate checkout.
The script exports the old commit's `rattle`, `antt` and `x86-model`
trees into fresh temporary storage. It ignores working tree edits. Trust
the selected commit before running its build scripts.

Follow the [Linux ARM64 toolchain setup](../bootstrap/README.md).
Use Bash 5, Python 3.9 or later and GNU tools. Keep `TMPDIR` absolute
and free of spaces. Cargo needs its dependencies available. The first
workflow's commit is shown below.

```sh
repo="$PWD"
commit=770aa00d271383e63fdb1323cd566a56c395f8bb
generated="$HOME/rattle-generated-$commit"
CARGO_BUILD_JOBS=2 bash macos/rebuild/regenerate.sh prepare "$repo" "$commit" "$generated"
```

The script calls the original `build_antt` with the faster settings used
by a seeded build, then runs `generate_sources` twice. It requires the
outputs to match byte for byte. It saves the ARM64 table listings and
compiler source ID used by the bootstrap, plus the logic hashes used to
recompute that ID across the full compiler. The bundle contains those
three files, the commit in `SOURCE`, and `SHA256SUMS`. It contains no
compiler. Transfer this whole folder and record the printed digest of
`SHA256SUMS` separately. The output directory must be new.

## Match the original handoff

Obtain the original handoff from the trusted Linux build and check its
own manifest digest through a trusted channel. Keep an untouched copy.
Set `HANDOFF` to a working copy and `EXPECTED_SHA256` to the separately
recorded **generated bundle** manifest digest. This check also runs
on a Mac with Python 3.9 or later.

```sh
bash macos/rebuild/regenerate.sh check "$generated" "$EXPECTED_SHA256" "$HANDOFF"
```

The check compares the exact source commit, both sets of file checksums,
and the compiler ID and file kind in every one of the 21 library headers.
The [header format](../../rattle/compiler/cli/header/src/lib.rt) uses the
first 16 hexadecimal digits of the [compiler source hash](../../rattle/bazel/hash_sources.sh).
That identifier checks compatibility. A match does not authenticate a
download or establish a reproducible build.

## Attach on Linux ARM64

Use the same repository and commit as in preparation. This step uses the
original dependency graph and needs no AnTT or Rust build.

```sh
bash macos/rebuild/regenerate.sh attach "$repo" "$generated" "$EXPECTED_SHA256" "$HANDOFF" --optimizer
```

This repeats the checks, restores the generated files in a fresh export,
recomputes the compiler ID with the original `hash_compiler`, and captures
the 81 bootstrap crates under `$HANDOFF/rebuild`. The optional
`--optimizer` flag includes the additional compiler sources under
`$HANDOFF/optimizer` using [capture.py](../optimizer/capture.py). Omit
it for just the bootstrap. Existing destination directories are refused.
Use storage that supports hard links. The original `SHA256SUMS` and
the files it lists stay unchanged.

Transfer the augmented handoff and compare the printed manifest digests.
Run the [native rebuild comparisons](README.md) on Apple Silicon. Only
those comparisons test whether the recovered sources reproduce the
assembly, library files, compiler and successive native stages.
