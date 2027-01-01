#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check-all.sh: the evidence of units A and B in one line. It runs
#
#   1. the library check of `a64`, with no cache: `a64/check.sh --no-cache` (every declaration checked afresh),
#   2. `a64/coverage.sh`: the constructors of `Instruction` that no group gives a meaning, but those that
#      `OUT_OF_SCOPE.txt` leaves out on purpose (it is empty or absent when nothing is left out),
#   3. the vector check: `tests/vectors/b2.py` (each hardware vector as a lemma proved by `refl`,
#      and what only `antt nf` can judge),
#
# and prints one line, then the failures if there are any. It exits 0 only if the library has no declaration
# that was rejected, no hole and no axiom, every constructor has an `exec` clause, and no vector is unexplained.
# The vectors of the constructors in `OUT_OF_SCOPE.txt` are counted on their own and do not fail it.
#
#   check-all.sh [--vectors DIR] [--classes integer,...] [--forms F,...] [--limit N]
#
# The arguments go to the vector check. Without --vectors, that is the sample in git, tests/vectors/sample: one
# vector of each form, a few hundred, where a full run of tests/vectors/run.sh records about 12,000.
# The line says which vectors it was. It runs on AArch64 Linux. The work
# goes to $REMOTE (default build/check/$AGENT in rattle/, with AGENT default `check-all`).
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
export ANTT=${ANTT:-$here/../../../../../antt/target/release/antt}
AGENT=${AGENT:-check-all}
REMOTE=${REMOTE:-$here/../../../../build/check/$AGENT}

[ "$(uname -s)/$(uname -m)" = Linux/aarch64 ] || { echo "check-all.sh: needs AArch64 Linux" >&2; exit 2; }
inside() { bash -c "$1"; }
tree=$here

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# 1. The library, with no cache.
inside "cd $tree/a64 && AGENT=$AGENT ./check.sh --no-cache" > "$work/library.txt" 2>&1
library_status=$?
admitted=$(grep -E 'library checked together' "$work/library.txt" | tail -1 | sed -E 's/.* ([0-9]+) declaration\(s\) admitted, ([0-9]+) not.*/\1/')
rejected=$(grep -E 'library checked together' "$work/library.txt" | tail -1 | sed -E 's/.* ([0-9]+) declaration\(s\) admitted, ([0-9]+) not.*/\2/')
modules=$(grep -E 'library checked together' "$work/library.txt" | tail -1 | sed -E 's/.*together: ([0-9]+) module.*/\1/')
holes=$(grep -E 'declaration\(s\) admitted, [0-9]+ rejected, [0-9]+ with holes' "$work/library.txt" |
  sed -E 's/.* ([0-9]+) with holes.*/\1/' | awk '{s += $1} END {print s + 0}')
axioms=$(grep -rE '^(pub )?axiom ' "$here"/a64/src --include='*.antt' 2> /dev/null | wc -l | tr -d ' ')
case $admitted$rejected in *[!0-9]* | '') admitted=0; rejected='?'; modules='?' ;; esac

# 2. The constructors that no group describes. (coverage.sh reads the repository, so it runs here.)
bash "$here/a64/coverage.sh" > "$work/coverage.txt" 2> "$work/coverage.err"
missing=$(sed -E 's/^([0-9]+) of ([0-9]+) .*/\1/' "$work/coverage.err" | tail -1)
total=$(sed -E 's/^([0-9]+) of ([0-9]+) .*/\2/' "$work/coverage.err" | tail -1)
left_out=$(sed -E 's/.*\(([0-9]+) more are out of scope\).*/\1/' "$work/coverage.err" | tail -1)
case $left_out in *[!0-9]* | '') left_out=0 ;; esac

# 3. The vectors. b2.py needs a --vectors; if the caller gives none, it gets the sample in git.
vectors_given=no
for argument in "$@"; do
  case $argument in --vectors | --vectors=*) vectors_given=yes ;; esac
done
sample=
[ "$vectors_given" = yes ] || sample="--vectors $tree/tests/vectors/sample"
inside "cd $tree/tests/vectors && AGENT=$AGENT python3 -u b2.py --work $REMOTE/b2 $sample $*" > "$work/vectors.txt" 2>&1
vector_status=$?
summary=$(grep -E '^summary:' "$work/vectors.txt" | tail -1)
unexplained=$(echo "$summary" | sed -E 's/^summary: [0-9]+ vectors, ([0-9]+) unexplained.*/\1/')
case $unexplained in *[!0-9]* | '') unexplained='?' ;; esac

line="A64 model: ${modules} modules, ${admitted} declarations admitted, ${rejected} not, ${holes:-?} holes, ${axioms} axioms"
line="$line | ${missing:-?} of ${total:-?} instructions without an exec clause (${left_out} more out of scope)"
count=$(echo "$summary" | sed -E 's/^summary: ([0-9]+) vectors, .*/\1/')
# The line has to say how much of the set it saw: nobody should take the sample for the whole.
which='the given vectors'
[ "$vectors_given" = yes ] || which='SAMPLE ONLY (git: the first vector of each form, not a full run)'
for argument in "$@"; do
  case $argument in --classes* | --forms* | --limit*) which="PART ONLY of $which" && break ;; esac
done
if [ -n "$summary" ]; then
  line="$line | vectors: ${which}, ${count} vectors, ${unexplained} unexplained; ${summary#*unexplained. }"
else
  line="$line | vectors: ${which}, the check did not finish"
fi
echo "$line"

ok=1
[ "$rejected" = 0 ] && [ "${holes:-1}" = 0 ] && [ "$axioms" = 0 ] || ok=0
[ "${missing:-1}" = 0 ] || ok=0
[ "$unexplained" = 0 ] || ok=0
if [ "$ok" = 0 ]; then
  echo
  [ "$rejected" = 0 ] || { echo "library:"; grep -E 'rejected|error|Error|not admitted' "$work/library.txt" | grep -v ' 0 rejected' | head -10 | cut -c1-240; echo; }
  [ "${missing:-1}" = 0 ] || { echo "no exec clause for:"; cat "$work/coverage.txt" | paste -sd' ' - | fold -s -w 110; echo; }
  if [ -z "$summary" ]; then
    echo "vectors (exit $vector_status):"; tail -20 "$work/vectors.txt" | cut -c1-240
  elif [ "$unexplained" != 0 ]; then
    echo "vectors:"; sed -n '/^report:/,$p' "$work/vectors.txt" | head -40 | cut -c1-240
  fi
  exit 1
fi
