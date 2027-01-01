#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Checks the AnTT files beside it, then that altered versions are refused.
# Run on AArch64 Linux from anywhere in a checkout, with ANTT set to a built checker.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/src" "$work/cache" "$work/darwin/src" "$work/processor/src/specs"
export ANTT_CACHE_DIR=$work/cache
cp -R "$root/rattle" "$work/rattle"
rm -rf "$work/rattle/build"
ln -s "$root/antt" "$work/antt"
ln -s "$root/x86-model" "$work/x86-model"
MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs bash "$work/rattle/bootstrap/mounts/generate.sh"
r=$work/rattle
cat > "$work/antt-project.json" <<END
{"name": "Jumps",
 "mounts": {
  "A64": "$r/compiler/backend/aarch64/model/a64",
  "Darwin": "$work/darwin",
  "Rattle.a64_assembler": "$r/build/mounts-proofs/a64_assembler",
  "Rattle.object": "$r/build/mounts-proofs/object",
  "Rattle.base": "$r/build/mounts-proofs/base",
  "Rattle.limits": "$r/build/mounts-proofs/limits",
  "RattleFunction": "$r/compiler/backend/aarch64/proofs/refinement/function",
  "RattleInstances": "$r/compiler/backend/refinement/instances",
  "Rattle.a64_processor": "$work/processor",
  "RattleLanguage": "$r/logic/semantics/language",
  "RattleDenotation": "$r/logic/semantics/denotation",
  "RattleMachine": "$r/logic/semantics/machine",
  "RattleMemory": "$r/logic/semantics/memory",
  "RattleTrees": "$r/logic/semantics/trees",
  "RattleIeee": "$r/logic/semantics/ieee",
  "RattleIntegers": "$r/logic/semantics/integers",
  "RattleLemmas": "$r/compiler/lemmas",
  "native": "$root/antt/lib/native",
  "std": "$root/antt/lib"},
 "native-extensions": ["nat", "char", "string"]}
END
cp "$here"/*.antt "$work/src/"
printf 'pub mod %s\n' Relax RelaxCases Relocated Holds Returns HoldsCases Launch > "$work/src/Lib.antt"
# The register theorems are those of ../src, a library of its own.
cp "$here"/../src/*.antt "$work/darwin/src/"
for f in "$work"/darwin/src/*.antt; do
    name=$(basename "$f" .antt)
    [[ $name == Lib ]] || echo "pub mod $name"
done > "$work/darwin/src/Lib.antt"
sed 's/"name": "Jumps"/"name": "Darwin"/; /"Darwin":/d' "$work/antt-project.json" > "$work/darwin/antt-project.json"
# The word that is fetched, under the name that ../src knows it by.
cp "$r/compiler/backend/aarch64/theory/processor/src/Fetch.antt" "$work/processor/src/specs/"
echo 'pub mod Fetch' > "$work/processor/src/specs.antt"
echo 'pub mod specs' > "$work/processor/src/Lib.antt"
sed 's/"name": "Jumps"/"name": "a64_processor"/; /"Darwin":/d; /"Rattle.a64_processor":/d' "$work/antt-project.json" > "$work/processor/antt-project.json"
cd "$work"
"$antt" --version
sha256sum "$antt" src/*.antt
"$antt" check -j "${JOBS:-2}" --step-limit 4000000000 src
# Each alteration must be refused where it was made.
refused() {
    cp "$here/$1" "src/$1"
    sed -i "s|$2|$3|" "src/$1"
    ! cmp -s "$here/$1" "src/$1"
    if "$antt" check -j "${JOBS:-2}" --step-limit 4000000000 src > refused.log 2>&1; then
        echo "error: accepted: $4" >&2; exit 1
    fi
    grep -q "src/$1:[0-9:]* \(TypeMismatch\|TacticRefused\|NoProofFound\)" refused.log || { cat refused.log >&2; exit 1; }
    echo "refused: $4"
    cp "$here/$1" "src/$1"
}
refused Relax.antt 'jump_word = 0xD61F0200' 'jump_word = 0xD61F0220' 'a veneer that jumps through x17'
refused RelaxCases.antt 'ltb d (2 ^ 27)' 'ltb d (2 ^ 28)' 'a short call accepted across 200 MiB'
refused Relocated.antt 'w % 1024 + field_value Low12' 'w % 512 + field_value Low12' 'an edit of an add that drops a register bit'
refused Holds.antt '2 ^ 27 - 1)' '2 ^ 28 - 1)' 'a branch accepted beyond 128 MiB'
refused Launch.antt 'bottom = imports + page + page' 'bottom = imports' 'a stack on the page of imports'
