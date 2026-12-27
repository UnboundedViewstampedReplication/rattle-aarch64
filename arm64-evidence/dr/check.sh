#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh OUT: checks the proofs of the committed checkout from an empty cache, then that altered versions are refused.
# It runs on any Linux in about two minutes with JOBS=4, and starts none of the files that it is about.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
mkdir "${1:?pass a fresh output folder}"
out=$(realpath "$1")
export ANTT_CACHE_DIR=$out/cache LC_ALL=C
mkdir "$ANTT_CACHE_DIR" "$out/tree"
git -C "$root" rev-parse HEAD
"$antt" --version
sha256sum "$antt" | cut -d' ' -f1

# The compiler's theory for AArch64, as ../loop/view.sh composes it, and a project beside it with the modules of src.
git -C "$root" archive HEAD rattle antt/lib antt/port antt/third_party x86-model arm64-evidence/{dr,launch,loop,ow} |
    tar -xf - -C "$out/tree"
evidence=$out/tree/arm64-evidence
(
    cd "$out/tree/rattle"
    bash bootstrap/mounts/generate.sh
    python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model
    bash "$evidence/ow/theory/view.sh"
    bash "$evidence/ow/theory/finite-process.sh" --prepare "$out/closed"
) >"$out/view.log" 2>&1 || { tail -20 "$out/view.log"; exit 1; }
project=$out/closed/bootstrap/proof
sed -i 's/"name": "RattleMiniProof"/"name": "ClosedImage"/' "$project/antt-project.json"
grep -q '"name": "ClosedImage"' "$project/antt-project.json"
rm "$project"/src/*.antt
cp "$evidence"/dr/src/*.antt "$evidence/loop/theory/LongestPieces.antt" "$project/src/"
# The check of a recorded launch, ../launch/theory, under this project's names, with what src uses of it public.
for module in "$evidence"/launch/theory/{Launch,Computed,Check}.antt "$evidence/dr/native/Observed.antt"; do
    sed -E 's/\bArmLaunch\./ClosedImage./g
            s/\bX86User\./Rattle.a64_linux_user.specs./g
            s/\bX86\./Rattle.a64_linux_chip.specs./g
            s/^  (observed|wellFormed) :/  pub \1 :/
            s/^  (abbrev )?(x|boot|machine) :/  abbrev pub \2 :/' "$module" >"$project/src/$(basename "$module")"
done
for module in "$project"/src/*.antt; do echo "pub mod $(basename "$module" .antt)"; done >"$out/Lib.antt"
mv "$out/Lib.antt" "$project/src/"

echo '== The proofs'
cd "$project"
for module in Pages Unwritten Fetching Launched Process Closed Canonical Linked Started LoopFile Recorded; do
    sha256sum "src/$module.antt"
    "$antt" check -j "${JOBS:-4}" "src/$module.antt" >"$out/$module.log" 2>&1 || { cat "$out/$module.log"; exit 1; }
    grep -oE "^src/$module.antt: [1-9][0-9]* declaration\(s\) admitted, 0 rejected, 0 with holes" "$out/$module.log"
    # The cache was empty, so whatever this run took from it, this run had put there. No axiom may be left.
    if grep -E '^axiom |rests on.*axiom' "$out/$module.log"; then exit 1; fi
done
python3 -I "$evidence/loop/literal.py" write src/LongestPieces.antt "$out/longest"
echo "d23f5a8332b601b4c1a2e1b7c26637bb78014bd931fe03bf3628ecf53eece4e2  $out/longest" | sha256sum --check --strict --quiet

echo '== Altered'
python3 -IB "$evidence/dr/broken.py" "$antt" "$project"
