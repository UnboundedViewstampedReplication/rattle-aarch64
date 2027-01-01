#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# intel-programs.sh COMPILER HASH OTHER OTHER_HASH
#
# Has two builds of the compiler write three small programs from this checkout's sources and compares the
# bytes. Every compiler has a hash of its own sources, HASH and OTHER_HASH, which may be in what it writes, so
# the files may also be equal but for that hash. Each program has to print what its test expects.
set -euo pipefail
[[ $# == 4 ]] || { echo 'usage: intel-programs.sh COMPILER HASH OTHER OTHER_HASH' >&2; exit 2; }
one=$(realpath -e "$1") two=$(realpath -e "$3")
cd "$(dirname "$0")/../../rattle"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

crates=()
for entry in core os,core access,core,os global,core alloc,core,global heap,core,access,os \
  std,core,access,alloc,global,heap,os; do
  name=${entry%%,*}
  crates+=("$name=library/$name/src/lib.rt${entry#"$name"}")
done

status=0
for program in bank game_of_life rpn; do
  folder=tests/first_programs/$program
  for side in 1 2; do
    compiler=$one
    [[ $side == 1 ]] || compiler=$two
    "$compiler" build --unproved --library-crates core,os,access,heap,global,alloc,std --crate-name "$program" \
      --output "$work/$program.$side" "${crates[@]}" "$program=$folder/src/main.rt,core,std"
    chmod +x "$work/$program.$side"
  done
  if cmp -s "$work/$program.1" "$work/$program.2"; then
    result='the same bytes'
  elif python3 -I - "$work/$program.1" "$2" "$work/$program.2" "$4" <<'PY'
import sys
first, mine, second, theirs = sys.argv[1:]
a, b = open(first, 'rb').read(), open(second, 'rb').read()
sys.exit(a != b.replace(theirs.encode(), mine.encode()))
PY
  then
    result="the same bytes but for the compiler's hash"
  else
    result="DIFFERENT: $(cmp "$work/$program.1" "$work/$program.2" 2>&1 || true)"
    status=1
  fi
  if ! "$work/$program.1" < /dev/null | cmp -s - "$folder/expected.txt"; then
    result="$result; WRONG OUTPUT"
    status=1
  fi
  echo "$program: $result"
done
exit $status
