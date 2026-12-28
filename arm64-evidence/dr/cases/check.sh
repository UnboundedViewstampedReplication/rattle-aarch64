#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh OUT [CHECK]: checks the certificates of the committed checkout, ten by default, makes their images again, and shows
# that false postconditions and other images are refused. It starts no ARM64 program. OUT is a fresh folder, or the one that
# ../contract/check.sh filled for the same commit, whose tree and cache save most of the time. CHECK is the script that knows
# the cases, cases/check.py by default, or larger/arms.py.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
mkdir -p "${1:?pass an output folder}"
out=$(realpath "$1") tree=$out/tree
export ANTT=$antt ANTT_CACHE_DIR=$out/tree/cache LC_ALL=C.UTF-8
git -C "$here" rev-parse HEAD | tee "$out/cases.commit"
"$antt" --version
sha256sum "$antt" | cut -d' ' -f1
if [ ! -d "$tree" ]; then
    bash "$here/../contract/tree.sh" "$out"
    cp "$out/cases.commit" "$out/commit"
elif ! cmp -s "$out/commit" "$out/cases.commit"; then
    echo "$out is about another commit"
    exit 1
fi
python3 -IB "$tree/arm64-evidence/dr/${2:-cases/check.py}" "$antt" "$tree"
