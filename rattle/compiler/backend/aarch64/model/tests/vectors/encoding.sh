#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# encoding.sh: checks that each vector's `inst` is the instruction that its `word` encodes, by the spec of
# `assembler/specs/Encoding.antt`. A vector says what the processor did with `word`, and the checker
# will step the model on `inst`, so the two have to be the same instruction.
#
#   encoding.sh PAIRS
#
# PAIRS has one line for each instruction: `inst`, a tab, and its word as eight hex digits. It
# needs `antt` (on the path, or ANTT), and mounts the crate as `assembler/tests/encoding/check.sh` does.

set -euo pipefail

pairs=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
rattle=${RATTLE:-$(cd "$(dirname "$0")/../../../../../.." && pwd)}
antt=${ANTT:-antt}
instructions=$rattle/compiler/backend/aarch64/assembler/specs/Instructions.antt
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

"$rattle/bootstrap/mounts/generate.sh" > /dev/null

mkdir -p "$work/src"
cat > "$work/antt-project.json" <<END
{
  "name": "a64_vectors_encoding",
  "mounts": {
    "Rattle.a64_assembler": "$rattle/build/mounts/a64_assembler",
    "RattleIntegers": "$rattle/logic/semantics/integers",
    "native": "$rattle/antt/lib/native",
    "std": "$rattle/antt/lib"
  },
  "native-extensions": ["nat", "char", "string"]
}
END
echo 'pub mod Test' > "$work/src/Lib.antt"

names=$(sed -n '/ use$/,$p' "$instructions" | tail -n +2 | tr ',' '\n' |
  sed -E 's/.* as //; s/^ *//; s/ *$//' | grep . | sort | paste -sd, | sed 's/,/, /g')
chunk=300
n=$(wc -l < "$pairs")
{
  echo 'from Prim.Native.Nat use ℕ'
  echo 'from Rattle.a64_assembler.specs.Encoding use encode'
  echo "from Rattle.a64_assembler.specs.Instructions use $names"
  echo 'from RattleIntegers.Integer use negsuc, pos'
  echo 'from std.Bool use false, true'
  echo 'from std.List use List, [], ◌++◌, ◌∷◌'
  echo
  echo 'all : List Instruction → List ℕ'
  echo 'all [] = []'
  echo 'all (i ∷ rest) = encode i ++ all rest'
  i=0
  while [ "$i" -lt "$n" ]; do
    echo
    echo "cases$((i / chunk)) : List Instruction"
    echo "cases$((i / chunk)) = ["
    cut -f1 "$pairs" | sed -n "$((i + 1)),$((i + chunk))p" | sed '$!s/$/,/; s/^/  /'
    echo ']'
    i=$((i + chunk))
  done
  echo
  echo 'bytes : List ℕ'
  echo -n 'bytes = '
  i=0
  while [ "$i" -lt "$n" ]; do
    [ "$i" -eq 0 ] || echo -n ' ++ '
    echo -n "all cases$((i / chunk))"
    i=$((i + chunk))
  done
  echo
} > "$work/src/Test.antt"

(cd "$work" && "$antt" check src > check.log 2>&1) || { cat "$work/check.log" >&2; exit 1; }
(cd "$work" && "$antt" nf --whole src/Test.antt bytes) | grep -v '^src/' | grep -oE '[0-9]+' > "$work/got"

# The words, as the four bytes that encode gives, least significant first.
cut -f2 "$pairs" | while read -r w; do
  printf '%d\n%d\n%d\n%d\n' $((16#${w:6:2})) $((16#${w:4:2})) $((16#${w:2:2})) $((16#${w:0:2}))
done > "$work/want"

if ! cmp -s "$work/got" "$work/want"; then
  paste <(paste -d' ' - - - - < "$work/got") <(paste -d' ' - - - - < "$work/want") "$pairs" |
    awk -F'\t' '$1 != $2 { print "line " NR ": " $3 ": the spec gives " $1 ", the assembler " $2 }' | head -20 >&2
  echo "error: some instructions of the vectors do not encode as their words" >&2
  exit 1
fi
echo "$n instructions encode as the words that the vectors ran"
