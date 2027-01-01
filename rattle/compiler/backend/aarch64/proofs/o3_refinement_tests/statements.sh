#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Each claim that upstream's lemmas make about the sample code has a proof: a `pub name :` line in the lemmas
# that the crate is built of, which are upstream's with `arm64/lemmas` over the files of the same names.
# Upstream has no list of the claims as `specs/Accepted`, so the names are the public ones of the files below.
# Not asked for, since AArch64's proof has no use for them: the helpers of `lemmas/Written/Listing` (laying
# out wrapper code) and of `lemmas/Witnesses/` (inputs, and that each code is never atomic).
set -eu
ours=
theirs=
claims=
for file; do
  case $file in
    */arm64/lemmas/*.antt) ours="$ours $file" ;;
    */codegen/common/refinement/tests/lemmas/*.antt)
      case ${file##*/refinement/tests/lemmas/} in
        Emissions.antt | Lowerings.antt | Generic.antt | Measuring.antt | WrongHalves.antt | Storing.antt | \
          Witnesses.antt | Written/WrongCode.antt) claims="$claims $file" ;;
      esac
      case ${file##*/refinement/tests/lemmas/} in
        # The crate is built without these.
        Witnesses.antt | Witnesses/* | Written.antt | Written/*) ;;
        *) theirs="$theirs $file" ;;
      esac
      ;;
  esac
done
[ -n "$claims" ] && [ -n "$ours" ] && [ -n "$theirs" ]
lemmas=$ours
for file in $theirs; do
  case " $ours " in
    *"/arm64/lemmas/${file##*/} "*) ;;
    *) lemmas="$lemmas $file" ;;
  esac
done
names=$(sed -n 's/^pub \([A-Za-z_0-9-]*\) :.*$/\1/p' $claims)
[ "$(echo "$names" | wc -l)" -eq 35 ]
missing=0
for name in $names; do
  if ! cat $lemmas | grep -q "^pub $name :"; then
    echo "no proof of $name" >&2
    missing=1
  fi
done
exit $missing
