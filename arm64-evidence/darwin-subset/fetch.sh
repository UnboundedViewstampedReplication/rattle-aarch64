#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# fetch.sh: puts the Darwin model of wcygan/rattle, at the commit that this map is about, in rattle/build, which git
# ignores. Only the folders that the checks read are written.
set -euo pipefail
commit=02ea19c125823f1d4cf46880b03e409fd852e521
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$root/rattle/build/peers/wcygan
if [ "$(cat "$out/COMMIT" 2>/dev/null || true)" = $commit ]; then exit 0; fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git init -q "$work/git"
GIT_LFS_SKIP_SMUDGE=1 git -C "$work/git" fetch -q --depth 1 --filter=blob:none https://github.com/wcygan/rattle $commit
mkdir "$work/tree"
git -C "$work/git" archive $commit arm64-model/antt rattle/compiler/backend/arm64/src \
    rattle/compiler/backend/codegen/arm64_baseline/src | tar x -C "$work/tree"
# Its project file takes the libraries of AnTT from beside it. Those are ours.
ln -s ../../../../antt "$work/tree/antt"
echo $commit > "$work/tree/COMMIT"
rm -rf "$out"
mkdir -p "$(dirname "$out")"
mv "$work/tree" "$out"
