#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Each statement has a proof: a `pub name : Statement` line in the lemmas that the crate is built of, which
# are upstream's with `arm64/lemmas` over the files of the same names.
set -eu
accepted=
refused=
ours=
theirs=
for file; do
  case $file in
    */codegen/quick/tests/specs/Accepted.antt) accepted=$file ;;
    */cut/specs/Refused.antt) refused=$file ;;
    */arm64/lemmas/*.antt) ours="$ours $file" ;;
    # The crate is built without upstream's `lemmas/Refused`.
    */codegen/quick/tests/lemmas/Refused.antt | */codegen/quick/tests/lemmas/Refused/*) ;;
    */codegen/quick/tests/lemmas/*.antt) theirs="$theirs $file" ;;
  esac
done
[ -n "$accepted" ] && [ -n "$refused" ] && [ -n "$ours" ] && [ -n "$theirs" ]
lemmas=$ours
for file in $theirs; do
  case " $ours " in
    *"/arm64/lemmas/${file##*/} "*) ;;
    *) lemmas="$lemmas $file" ;;
  esac
done
names=$(sed -n 's/^abbrev pub \([A-Za-z]*\) : Type 1$/\1/p' "$accepted" "$refused")
[ "$(echo "$names" | wc -l)" -eq 25 ]
missing=0
for name in $names; do
  if ! cat $lemmas | grep -q "^pub [a-z_]* : $name\$"; then
    echo "no proof of $name" >&2
    missing=1
  fi
done
exit $missing
