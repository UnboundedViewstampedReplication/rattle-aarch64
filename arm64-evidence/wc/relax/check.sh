#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Checks Relax.antt, RelaxCases.antt and Relocated.antt, then that three altered versions are refused.
# Run on AArch64 Linux from anywhere in a checkout, with ANTT set to a built checker.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/src" "$work/cache" "$work/darwin/src"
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
  "RattleIeee": "$r/logic/semantics/ieee",
  "RattleIntegers": "$r/logic/semantics/integers",
  "RattleLemmas": "$r/compiler/lemmas",
  "native": "$root/antt/lib/native",
  "std": "$root/antt/lib"},
 "native-extensions": ["nat", "char", "string"]}
END
cp "$here"/*.antt "$work/src/"
printf 'pub mod %s\n' Relax RelaxCases Relocated > "$work/src/Lib.antt"
# The register theorems are those of ../src, a library of its own.
cp "$here"/../src/*.antt "$work/darwin/src/"
for f in "$work"/darwin/src/*.antt; do
    name=$(basename "$f" .antt)
    [[ $name == Lib ]] || echo "pub mod $name"
done > "$work/darwin/src/Lib.antt"
sed 's/"name": "Jumps"/"name": "Darwin"/; /"Darwin":/d' "$work/antt-project.json" > "$work/darwin/antt-project.json"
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
    grep -q "src/$1:[0-9:]* \(TypeMismatch\|TacticRefused\)" refused.log || { cat refused.log >&2; exit 1; }
    echo "refused: $4"
    cp "$here/$1" "src/$1"
}
refused Relax.antt 'jump_word = 0xD61F0200' 'jump_word = 0xD61F0220' 'a veneer that jumps through x17'
refused RelaxCases.antt 'ltb d (2 ^ 27)' 'ltb d (2 ^ 28)' 'a short call accepted across 200 MiB'
refused Relocated.antt 'w % 1024 + field_value Low12' 'w % 512 + field_value Low12' 'an edit of an add that drops a register bit'
