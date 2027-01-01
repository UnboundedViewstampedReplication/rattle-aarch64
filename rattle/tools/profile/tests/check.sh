#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh COUNTING COMPILER OUT: COUNTING is a compiler with counting.patch, and COMPILER any compiler of
# the same sources' passes. Builds main.rt with COUNTING, checks what it counted, and has COMPILER build it
# again at O3 with those lines as the profile. Run from the root of the tree, whose patch wrote counts.rt.
set -euo pipefail

counting=$1 compiler=$2 out=$3
tests=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out/src"
cp "$tests/main.rt" compiler/base/src/counts.rt "$out/src"

L=library
library=(core=$L/core/src/lib.rt os=$L/os/src/lib.rt,core access=$L/access/src/lib.rt,core,os
  global=$L/global/src/lib.rt,core alloc=$L/alloc/src/lib.rt,core,global heap=$L/heap/src/lib.rt,core,access,os
  std=$L/std/src/lib.rt,core,access,alloc,global,heap,os)

# build COMPILER OUTPUT OPTION..
build() {
  "$1" build --unproved -O3 --library-crates core,os,access,global,alloc,heap,std --crate-name base \
    --output "$2" "${@:3}" "${library[@]}" "base=$out/src/main.rt,core,std"
}

fail() {
  echo "$1" >&2
  cat "$out/printed" >&2
  exit 1
}

build "$counting" "$out/counted"
rm -f "$out/counts"
"$out/counted" "$out/counts" > "$out/printed"
grep -qx 'sum 372530' "$out/printed" || fail "wrong sum"

# A count of runs is written by its number of bits: 8 for 250, a for 750 and for 1000.
digits() {
  awk -v name="$1" '$1 == "f" && $5 == name { print $4 }' "$out/printed"
}
[[ $(digits base::odd) =~ ^8+$ ]] || fail "odd ran 250 times, not $(digits base::odd)"
[[ $(digits base::work) == *a* && $(digits base::work) == *8* ]] || fail "work: $(digits base::work)"
grep -q '^c ' "$out/printed" || fail "no calls"

# The exact counts: 1000 rounds, 750 without the call and 250 with it.
od -An -v -tu8 -w8 "$out/counts" | tr -d ' ' > "$out/raw"
for count in 1000 750 250; do
  grep -qx "$count" "$out/raw" || fail "no block ran $count times"
done

grep '^[cf] ' "$out/printed" > "$out/profile.txt"
build "$compiler" "$out/guided" --profile "$out/profile.txt"
[ "$("$out/guided" "$out/counts2" | head -n 1)" = "sum 372530" ] || fail "wrong sum with the profile"
echo "counts and profile: ok"
cat "$out/profile.txt"
