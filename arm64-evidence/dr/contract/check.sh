#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh OUT: checks the certificate of the committed checkout from an empty cache, makes its image again, and shows that a
# changed source, contract, entry point or image is refused. It starts no ARM64 program.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
mkdir "${1:?pass a fresh output folder}"
out=$(realpath "$1") tree=$out/tree
export ANTT=$antt ANTT_CACHE_DIR=$out/tree/cache LC_ALL=C.UTF-8
git -C "$here" rev-parse HEAD | tee "$out/commit"
"$antt" --version
sha256sum "$antt" | cut -d' ' -f1

bash "$here/tree.sh" "$out"
evidence=$tree/arm64-evidence
cd "$tree/rattle"

echo '== The proofs'
for module in Contract Readings Scripts Stored Evaluated Front Bound Certificate Answer Relation Turns Killed Runs Shared Original Compared; do
    sha256sum "contract/src/$module.antt"
    "$antt" check --step-limit 400000000000 --memory-limit "${MEMORY:-9GiB}" -j "${JOBS:-4}" "contract/src/$module.antt" \
        >"$out/$module.log" 2>&1 || { cat "$out/$module.log"; exit 1; }
    grep -oE "^contract/src/$module.antt: [1-9][0-9]* declaration\(s\) admitted, 0 rejected, 0 with holes" "$out/$module.log"
    # The cache was empty, so whatever this run took from it, this run had put there. No axiom may be left.
    if grep -E '^axiom |rests on.*axiom' "$out/$module.log"; then exit 1; fi
done

echo '== The data'
# What the certificate is about is this source and this image, and both come out the same when they are made again.
python3 -I "$evidence/loop/literal.py" write contract/src/Pieces.antt "$tree/answer"
echo "dc6d5ae63f5515097ea8588265fd7def4b9af74b7c66830096c259b06ad805f2  $tree/answer" | sha256sum --check --strict --quiet
cp -r contract again
bash "$evidence/dr/contract/make.sh" "$tree" again "$evidence/dr/contract/answer/answer.rt" main "$out/again" >"$out/again.log" 2>&1 ||
    { cat "$out/again.log"; exit 1; }
for module in Given Lowered Hints Pieces; do cmp "again/src/$module.antt" "contract/src/$module.antt"; done
echo 'the source, the program, the hints and the image are the same again'

echo '== Altered'
python3 -IB "$evidence/dr/contract/altered.py" "$antt" "$tree"
