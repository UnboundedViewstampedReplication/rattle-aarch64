#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Checks Relax.antt and RelaxCases.antt, then that an altered veneer and an altered claim are refused.
# Run on AArch64 Linux from anywhere in a checkout, with ANTT set to a built checker.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/src" "$work/cache"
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
cp "$here"/Relax*.antt "$work/src/"
printf 'pub mod Relax\npub mod RelaxCases\n' > "$work/src/Lib.antt"
cd "$work"
"$antt" --version
sha256sum "$antt" src/Relax*.antt
"$antt" check -j "${JOBS:-2}" --step-limit 4000000000 src
# Each alteration must give a type mismatch.
refused() {
    cp "$here/$1" "src/$1"
    sed -i "s|$2|$3|" "src/$1"
    ! cmp -s "$here/$1" "src/$1"
    if "$antt" check -j "${JOBS:-2}" --step-limit 4000000000 src > refused.log 2>&1; then
        echo "error: accepted: $4" >&2; exit 1
    fi
    grep -q TypeMismatch refused.log || { cat refused.log >&2; exit 1; }
    echo "refused (TypeMismatch): $4"
    cp "$here/$1" "src/$1"
}
refused Relax.antt 'jump_word = 0xD61F0200' 'jump_word = 0xD61F0220' 'a veneer that jumps through x17'
refused RelaxCases.antt 'ltb d (2 ^ 27)' 'ltb d (2 ^ 28)' 'a short call accepted across 200 MiB'
