#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Compares the statements here with upstream's: of lemmas/Unrelated.antt, and the definitions that they name,
# and of lemmas/Inhabited.antt, lemmas/Refused.antt, lemmas/Right.antt and lemmas/Relay.antt.
set -eu
ours=$1
inhabited=$2
refused=$3
right=$4
relay=$5
shift 5
upstream=
for file; do
  case $file in */emission/tests/lemmas/Unrelated.antt) upstream=$file ;; esac
done
[ -n "$upstream" ]
statements() {
  awk '
    /^pub [a-z_]+/ { name = $2; inside = 1; print; next }
    /^abbrev (abort_if_less|HasCheck|IsJump|label_and_return|CallsOnTheWay)/ { name = ""; inside = 2 }
    inside == 1 && ($1 == name || /^unfolding/) { inside = 0 }
    inside == 2 && NF == 0 { inside = 0 }
    inside { print }
  ' "$1"
}
[ "$(statements "$upstream" | grep -c '^pub ')" -eq 7 ]
if [ "$(statements "$upstream")" != "$(statements "$ours")" ]; then
  echo "the statements differ" >&2
  exit 1
fi

# A statement of these is one line, `pub name : ...`.
for mine in "$inhabited" "$refused" "$right" "$relay"; do
  case $mine in *Right.antt | *Relay.antt) count=1 ;; *) count=3 ;; esac
  theirs=
  for file; do
    case $file in */emission/tests/lemmas/"${mine##*/}") theirs=$file ;; esac
  done
  [ -n "$theirs" ]
  [ "$(grep -c '^pub [a-z_]* : ' "$theirs")" -eq "$count" ]
  if [ "$(grep '^pub [a-z_]* : ' "$theirs")" != "$(grep '^pub [a-z_]* : ' "$mine")" ]; then
    echo "the statements of ${mine##*/} differ" >&2
    exit 1
  fi
done
