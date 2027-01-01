#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Recover the generated sources missing from an older trusted Linux handoff.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
usage() {
    echo "usage: bash regenerate.sh prepare REPOSITORY COMMIT NEW_BUNDLE" >&2
    echo "       bash regenerate.sh check BUNDLE EXPECTED_SHA256 HANDOFF" >&2
    echo "       bash regenerate.sh attach REPOSITORY BUNDLE EXPECTED_SHA256 HANDOFF [--optimizer]" >&2
    exit 2
}
die() { echo "regenerate: $*" >&2; exit 1; }

# The two generated bootstrap crates plus logic_hashes, needed to reproduce
# the whole compiler source ID. Keep the bundle independent of a handoff.
paths=(build/compiler/backend/aarch64/tables/listings/src/lib.rt
       build/compiler/cli/source-hash/src/lib.rt
       build/compiler/proving/logic-hashes/src/lib.rt)
check_bundle() {
    python3 -B - "$here" "$bundle" "$expected" "$folder" "${paths[@]}" <<'PY'
from pathlib import Path
import re
import sys

here, bundle, expected, folder, *paths = sys.argv[1:]
sys.path.insert(0, here)
from inputs import handoff, build

root = Path(bundle)
sums = root / "SHA256SUMS"
if handoff.digest(sums) != expected:
    sys.exit("regenerate: wrong bundle manifest digest")
files = ["SOURCE", *paths]
for name in files:
    path = root / name
    if path.resolve(strict=True) != path:
        sys.exit(f"regenerate: linked bundle path {name}")
manifest = "".join(f"{handoff.digest(root / name)}  {name}\n" for name in files)
if sums.read_bytes() != manifest.encode():
    sys.exit("regenerate: bundle contents differ from manifest")
source = (root / "SOURCE").read_bytes()
result = re.fullmatch(rb'#!\[dialect\(Rust\)\]\npub const HASH: &\[u8\] = b"([0-9a-f]{16})";\n',
                      (root / paths[1]).read_bytes())
if not result or not re.fullmatch(rb"[0-9a-f]{40}\n", source):
    sys.exit("regenerate: invalid generated compiler ID or SOURCE")
compiler_id = result[1]
if folder:
    target = Path(folder)
    handoff.verify(target)
    handoff.digest(target / "SOURCE")
    if (target / "SOURCE").read_bytes() != source:
        sys.exit("regenerate: SOURCE differs from the original Linux handoff")
    # rattle/compiler/cli/header/src/lib.rt and cli/src/header.rt.
    for name in build.LIB_FILES:
        with (target / "lib" / name).open("rb") as file:
            header = file.readline(100)
        if header != b"rattle " + compiler_id + b" " + name.split(".")[-1].encode() + b"\n":
            sys.exit(f"regenerate: compiler ID or file kind differs in {name}")
    print(f"Matched {len(build.LIB_FILES)} library headers and the handoff's SOURCE")
print(f"Verified bundle for {source.decode().strip()}, compiler ID {compiler_id.decode()}")
PY
}

mode=${1:-}
folder=
optimizer=
case "$mode" in
    prepare)
        [[ $# == 4 ]] || usage
        repo=$2 commit=$3 destination=$4
        [[ ! -e $destination && ! -L $destination ]] || die 'bundle already exists'
        ;;
    check)
        [[ $# == 4 ]] || usage
        bundle=$(cd "$2" && pwd -P)
        expected=$3
        folder=$(cd "$4" && pwd -P)
        check_bundle
        exit 0
        ;;
    attach)
        [[ $# == 5 || $# == 6 ]] || usage
        repo=$2
        bundle=$(cd "$3" && pwd -P)
        expected=$4
        folder=$(cd "$5" && pwd -P)
        if [[ $# == 6 ]]; then
            [[ $6 == --optimizer ]] || usage
            [[ -f $here/../optimizer/capture.py ]] || die 'missing optimizer/capture.py'
            optimizer=1
        fi
        check_bundle
        commit=$(cat "$bundle/SOURCE")
        ;;
    *) usage ;;
esac
[[ $(uname -s) == Linux && $(uname -m) == aarch64 ]] || die 'generation and attachment require Linux ARM64'
[[ $commit =~ ^[0-9a-f]{40}$ ]] || die 'supply a full lowercase Git commit ID'
repo=$(cd "$repo" && pwd -P)
[[ $(git -C "$repo" rev-parse --verify "$commit^{commit}") == "$commit" ]] || die 'missing exact commit'
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
[[ $scratch == /* && $scratch != *[[:space:]]* ]] || die 'use a temporary filesystem with an absolute path without spaces'
# Export the specified commit, ignoring any local edits and old build products.
git -C "$repo" archive "$commit" -- rattle antt x86-model | tar -xf - -C "$scratch"
tree=$scratch/rattle
export RATTLE_BACKEND=aarch64 RATTLE_MUSL=aarch64-unknown-linux-musl
unset X86_MODEL MOUNTS_EXTRA MOUNTS_OUT RUN_UNDER

if [[ $mode == prepare ]]; then
    destination=$(realpath -m "$destination")
    mkdir -p "$(dirname "$destination")"
    bundle=$(mktemp -d "$(dirname "$destination")/.generated.XXXXXXXX")
    trap 'rm -rf -- "$scratch" "$bundle"' EXIT
    (
        cd "$tree"
        source bootstrap/steps.sh
        bootstrap/check-lse.sh
        mkdir build
        export ANTT_CACHE_DIR=$scratch/antt-cache
        # The same faster AnTT build used by a seeded bootstrap.
        build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
        generate_sources
        printf '%s\n' "$commit" > "$bundle/SOURCE"
        cp --parents "${paths[@]}" "$bundle"
        # Confirm both evaluations before publishing the three generated files.
        generate_sources
        for path in "${paths[@]}"; do cmp "$path" "$bundle/$path"; done
    )
    (cd "$bundle" && sha256sum SOURCE "${paths[@]}" > SHA256SUMS)
    expected=$(sha256sum "$bundle/SHA256SUMS" | cut -d' ' -f1)
    check_bundle
    mv -Tn "$bundle" "$destination"
    [[ ! -e $bundle ]] || die 'another file appeared at the destination'
    trap 'rm -rf -- "$scratch"' EXIT
    echo "Bundle SHA256SUMS digest $expected"
    exit 0
fi

# No Rust or AnTT build is required to attach a previously verified bundle.
(cd "$bundle" && cp --parents "${paths[@]}" "$tree")
(
    cd "$tree"
    source bootstrap/steps.sh
    hash_compiler | compiler/cli/source-hash/quote.sh | cmp - "${paths[1]}"
)
python3 -B - "$here" "$tree" "$folder" "$optimizer" <<'PY'
from pathlib import Path
import os
import subprocess
import sys
import tempfile

here, tree, folder = map(Path, sys.argv[1:4])
sys.path.insert(0, str(here))
import inputs
from inputs import handoff

requested = ["rebuild"] + (["optimizer"] if sys.argv[4] else [])
for name in requested:
    if os.path.lexists(folder / name):
        sys.exit(f"regenerate: {name}/ already exists, use a pristine handoff")
sha = handoff.digest(folder / "SHA256SUMS")
with tempfile.TemporaryDirectory(dir=folder) as temp:
    stage = Path(temp)
    (stage / "lib").mkdir()
    for name in (*handoff.FILES, "SHA256SUMS", "SOURCE"):
        os.link(folder / name, stage / name)
    handoff.verify(stage)
    inputs.capture(tree, stage / "rebuild", sha)
    if "optimizer" in requested:
        subprocess.run([sys.executable, "-B", here.parent / "optimizer/capture.py",
                        stage, "--tree", tree], check=True)
    handoff.verify(folder)
    if handoff.digest(folder / "SHA256SUMS") != sha:
        sys.exit("regenerate: original handoff changed during capture")
    for name in requested:
        (stage / name).rename(folder / name)
print("Added " + " and ".join(requested) + " sources. Native rebuild comparisons remain required.")
PY
