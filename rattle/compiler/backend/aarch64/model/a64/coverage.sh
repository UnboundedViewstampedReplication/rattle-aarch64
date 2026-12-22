#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# coverage.sh: the constructors of `Instruction` (in src/instruction.rt of the assembler) that no
# group of the model gives a meaning to yet, that is, that have no `exec` clause in src/Insn. Run it
# on the Mac, in the repository. `Step.exec` answers `unmodelled` for them. The names in `../OUT_OF_SCOPE.txt` are
# not counted: they are left out on purpose, and `check-all.sh` says how many vectors they have.

set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
rt=$here/../../assembler/src/instruction.rt
# The variants of `pub enum Instruction`: a name at the start of a line, up to the closing brace.
names=$(awk '/^pub enum Instruction \{/ {on=1; next} on && /^\}/ {exit} on && /^    [A-Z]/ {sub(/^    /, ""); sub(/[(,].*/, ""); print}' "$rt")
# The constructors that the proof stream leaves out, in ../OUT_OF_SCOPE.txt: a name at the start of a line.
scope=$here/../OUT_OF_SCOPE.txt
left_out=""
[ -f "$scope" ] && left_out=$(awk '!/^#/ && NF { print $1 }' "$scope")
missing=0
skipped=0
for n in $names; do
  if ! grep -qE "^exec \($n( |\))|^exec $n( |\()" "$here"/src/Insn/*.antt; then
    if echo "$left_out" | grep -qx "$n"; then
      skipped=$((skipped + 1))
    else
      echo "$n"
      missing=$((missing + 1))
    fi
  fi
done
echo "$missing of $(echo "$names" | wc -l | tr -d ' ') instructions have no exec clause ($skipped more are out of scope)" >&2
