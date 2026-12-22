#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks the encoding spec against an assembler. Each line of cases.tsv has an instruction as
# the spec writes it, a tab, and the same instruction in assembly. Needs antt on the path (or ANTT), and the GNU
# assembler, linker and objcopy for aarch64, which AS, LD and OBJCOPY may name.

set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
rattle=$(cd "$here/../../../../../.." && pwd)
antt=${ANTT:-antt}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

"$rattle/bootstrap/mounts/generate.sh"

mkdir -p "$work/src"
cat > "$work/antt-project.json" <<END
{
  "name": "a64_encoding_test",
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

names=$(sed -n '/ use$/,$p' "$here/../../specs/Instructions.antt" | tail -n +2 | tr ',' '\n' |
  sed -E 's/.* as //; s/^ *//; s/ *$//' | grep . | sort | paste -sd, | sed 's/,/, /g')
{
  echo 'from Prim.Native.Nat use ℕ'
  echo 'from Rattle.a64_assembler.specs.Encoding use encode'
  echo "from Rattle.a64_assembler.specs.Instructions use $names"
  echo 'from RattleIntegers.Integer use negsuc, pos'
  echo 'from std.Bool use false, true'
  echo 'from std.List use List, [], ◌++◌, ◌∷◌'
  echo
  echo 'cases : List Instruction'
  echo 'cases = ['
  cut -f1 "$here/cases.tsv" | sed '$!s/$/,/; s/^/  /'
  echo ']'
  echo
  echo 'all : List Instruction → List ℕ'
  echo 'all [] = []'
  echo 'all (i ∷ rest) = encode i ++ all rest'
  echo
  echo 'bytes : List ℕ'
  echo 'bytes = all cases'
  echo
  echo 'refused : List Instruction'
  echo 'refused = ['
  sed '$!s/$/,/; s/^/  /' "$here/refused.txt"
  echo ']'
  echo
  echo 'refused_bytes : List ℕ'
  echo 'refused_bytes = all refused'
} > "$work/src/Test.antt"

(cd "$work" && "$antt" check src > check.log 2>&1) || { cat "$work/check.log" >&2; exit 1; }
(cd "$work" && "$antt" nf --whole src/Test.antt bytes) | grep -v '^src/' | grep -oE '[0-9]+' > "$work/got"
# What refused.txt names has no word, since a register is where its number means the other one.
(cd "$work" && "$antt" nf --whole src/Test.antt refused_bytes) | grep -v '^src/' | grep -oE '[0-9]+' > "$work/refused_got" || true
if [ -s "$work/refused_got" ]; then
  echo "error: an instruction of refused.txt has a word" >&2
  exit 1
fi

{ echo '.arch armv8.1-a'; echo '.text'; cut -f2 "$here/cases.tsv" | sed 's/^/  /'; } > "$work/want.s"
# Linking resolves the page-relative forms, which the assembler leaves as relocations.
"${AS:-as}" "$work/want.s" -o "$work/want.o"
"${LD:-ld}" -Ttext=0 -e 0 "$work/want.o" -o "$work/want.elf"
"${OBJCOPY:-objcopy}" -O binary -j .text "$work/want.elf" "$work/want.bin"
od -An -v -tu1 "$work/want.bin" | grep -oE '[0-9]+' > "$work/want"

if ! cmp -s "$work/got" "$work/want"; then
  # One line for each instruction whose word differs.
  paste <(paste -d' ' - - - - < "$work/got") <(paste -d' ' - - - - < "$work/want") "$here/cases.tsv" |
    awk -F'\t' '$1 != $2 { print "line " NR ": " $4 ": the spec gives " $1 ", the assembler " $2 }' >&2
  echo "error: the encodings differ from the assembler's" >&2
  exit 1
fi
echo "$(wc -l < "$here/cases.tsv") instructions encode as the assembler encodes them, and $(wc -l < "$here/refused.txt") have no word"
