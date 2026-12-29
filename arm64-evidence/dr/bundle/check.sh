#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh OUT: checks the 14 cases of rights/, gives bundle.py what it must refuse, and then builds a bundle and runs a copy
# of it, all from the committed checkout. The last step needs ARM64 Linux. OUT is a fresh folder, or the one that
# ../contract/check.sh filled for the same commit, whose tree and cache save half of the time.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
mkdir -p "${1:?pass an output folder}"
out=$(realpath "$1") tree=$out/tree
git -C "$here" rev-parse HEAD | tee "$out/bundle.commit"
"$antt" --version
sha256sum "$antt" | cut -d' ' -f1
if [ ! -d "$tree" ]; then
    bash "$here/../contract/tree.sh" "$out"
    cp "$out/bundle.commit" "$out/commit"
elif ! cmp -s "$out/commit" "$out/bundle.commit"; then
    echo "$out is about another commit"
    exit 1
fi
python3 -IB "$tree/arm64-evidence/dr/bundle/rights.py" "$antt" "$tree"
python3 -IB "$tree/arm64-evidence/dr/bundle/refuse.py" "$antt" "$tree"
python3 -IB "$tree/arm64-evidence/dr/bundle/native.py" "$antt" "$tree"
