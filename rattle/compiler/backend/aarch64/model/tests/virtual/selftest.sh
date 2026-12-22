#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# selftest.sh: shows that the check can fail. It makes three mistakes in a copy of the specs, one at a time, in the
# lowering and in `Machine.antt`, and runs a short check for each: every one has to be found. It needs what
# run.sh needs, and works in WORK (by default a new directory).
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
rattle=$(cd "$here/../../../../../.." && pwd)
specs=$here/../../../virtual/specs
work=${WORK:-$(mktemp -d)}
[ -n "${SKIP_MOUNTS:-}" ] || MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs "$rattle/bootstrap/mounts/generate.sh"
mkdir -p "$work"
gcc -O2 -static -fno-stack-protector -o "$work/record" "$here/../vectors/record.c"

mutate() {  # name, file, sed expression, groups
  rm -rf "$work/specs-$1" "$work/w-$1"
  cp -r "$specs" "$work/specs-$1"
  sed -i "$3" "$work/specs-$1/$2"
  if cmp -s "$specs/$2" "$work/specs-$1/$2"; then echo "selftest: $1: the edit changed nothing" >&2; exit 1; fi
  echo "== $1"
  (cd "$here" && RATTLE=$rattle VSPECS=$work/specs-$1 RECORD=$work/record python3 -B virt.py "$work/w-$1" "$work/out-$1" --count "${5:-24}" --groups "$4" --forms "${6:-}" --chunk 12 |
    grep -E "cases differ|MayGive") || true
}

mutate lowering-register Lowering.antt 's/^real Rcx = A.X3/real Rcx = A.X4/' alu 24
mutate lowering-condition Lowering.antt 's/^condition Below = A.Below/condition Below = A.BelowOrEqual/' test 60 'Set'
mutate machine-carry Machine.antt 's/(carried (leb (2 ^ 64) total))) (set_register r (wrap total) s)/(carried (ltb (2 ^ 64) total))) (set_register r (wrap total) s)/' alu 40 'Adc reg'
mutate machine-shift Machine.antt 's/execute (Shift Shl r) _ _ s = compute r (wrap (s.register r \* 2 ^ (s.register Rcx % 64))) s/execute (Shift Shl r) _ _ s = compute r (wrap (s.register r * 2 ^ (s.register Rcx % 32))) s/' arith 40 'Shift Shl'
