#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh OUT: checks the proof about the longest loop from an empty cache, and that altered versions are refused.
# It takes about ten minutes with JOBS=4 and 9 GiB of memory, and never runs the loop.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
mkdir "${1:?pass a fresh output folder}"
out=$(realpath "$1")
git -C "$here" rev-parse HEAD
"$antt" --version
sha256sum "$antt"
ANTT=$antt bash "$here/view.sh" "$out/tree" >"$out/view.log" 2>&1 || { tail -20 "$out/view.log"; exit 1; }
cd "$out/tree/rattle"
export ANTT_CACHE_DIR=$out/tree/cache LC_ALL=C
limits=(--step-limit 400000000000 --memory-limit "${MEMORY:-7GiB}")

echo "== The proof"
sha256sum loop/src/*.antt
"$antt" check "${limits[@]}" -j "${JOBS:-4}" loop/src/Longest.antt >"$out/proof.log" 2>&1 || { cat "$out/proof.log"; exit 1; }
grep -oE '^loop/src/Longest.antt: [1-9][0-9]* declaration\(s\) admitted, 0 rejected, 0 with holes' "$out/proof.log"
# The cache was empty, so whatever this run took from it, this run had put there. No axiom may be left.
if grep -E '^axiom |rests on.*axiom' "$out/proof.log"; then exit 1; fi
for module in Countdown Exits Process Program; do
    "$antt" check "${limits[@]}" -j "${JOBS:-4}" "loop/src/$module.antt" >"$out/$module.log" 2>&1
    grep -oE "^loop/src/$module.antt: [1-9][0-9]* declaration\(s\) admitted, 0 rejected, 0 with holes" "$out/$module.log"
done
python3 -I "$here/literal.py" write loop/src/LongestPieces.antt "$out/longest"
sha256sum "$out/longest" | sed "s|$out/||"

echo "== Altered"
ANTT=$antt bash "$here/controls.sh" "$out/tree" "$out"
