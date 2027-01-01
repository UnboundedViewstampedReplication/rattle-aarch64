# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# resize.py ASSEMBLE: a function's code can be longer at its final address than where the survey measured it (arm64 builds addresses
# with more instructions when they are larger). The hints are not trusted, so lay out again with the sizes at the final addresses until
# they stand still. Changes the copy of assemble.sh that compute.sh runs.
import sys
s = open(sys.argv[1]).read()
i = s.index('# Writes a module of entries for each batch'); j = s.index('# The ids go in a search tree'); k = s.index('# The executable.')
layout, statics = s[i:j], s[j:k]
assert statics.strip().endswith("define Statics 'List ℕ'"), statics[-200:]
again = r'''{ cat "$imports"; cat <<'IMPORTS'
from RattleMini.Program use define as contents_at
from RattleMini.Linker.Directory use places
from Rattle.object.specs.Contents use size_of
from std.Option use some, none
IMPORTS
} > imports-sizes
for pass in 1 2 3 4 5 6; do
rm -f Entries* src/Entries*
sed -i '/Entries\|Layout/d' src/Lib.antt
''' + layout + r'''awk '$1 == "code" && $6 ~ /^\(?function_item/ { item = substr($0, length($1 $2 $3 $4 $5) + 6)
  printf "(elim (places Layout (%s)) [ some at ↦ elim (contents_at Whole Statics (places Layout) (%s) at) [ some c ↦ size_of c | none ↦ 0 ] | none ↦ 0 ]) ∷ ", item, item }
  END { print "[]" }' items > sizes.term
imports=$PWD/imports-sizes evaluate "Sizes$pass" 'List ℕ' Whole Statics Layout < sizes.term
grep -oE '[0-9]+' "Sizes$pass" > sizes.now
awk 'NR == FNR { size[++n] = $1; next } $1 == "code" && $6 ~ /^\(?function_item/ { k++; if (size[k] + 0 == 0) { print "no code: " $0 > "/dev/stderr"; exit 1 }
  if (size[k] != $3) { changed++; $3 = size[k] } } { print } END { print changed + 0 > "changed" }' sizes.now items > items.new
mv items.new items
echo "layout $pass: $(cat changed) functions change size" >&2
[ "$(cat changed)" != 0 ] || break
done
[ "$(cat changed)" = 0 ]
'''
open(sys.argv[1], 'w').write(s[:i] + statics + again + s[k:])
