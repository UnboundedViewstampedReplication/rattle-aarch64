#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh [--classes C,...] [--count N] [--no-record]: runs the small machine on the hardware vectors of
# `model/tests/vectors`, and checks that it does what the processor did.
#
# It records the vectors (about 10 seconds, and about 2,000 for a class unless `--count` says), writes a project
# that runs the machine on them with `gen.py`, checks it with `antt`, and compares with `compare.py`. `antt`
# refuses a claim of `MayGive64` or of `CanExecute64` that is false. It needs AArch64 Linux, antt (on the path,
# or ANTT), python3, gcc and the GNU assembler. The work goes in $WORK, by default a new directory;
# `--no-record` takes the vectors that the last run left there. SKIP_MOUNTS=1 keeps the mounts of build/.
# Of the 1,000 and more checks, about 5 minutes.

set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
small=$(cd "$here/../.." && pwd)
rattle=$(cd "$small/../../../../.." && pwd)

classes=integer,memory,atomic,control,float,vector
count=()
record=1
while [ $# -gt 0 ]; do
  case $1 in
    --classes) classes=$2; shift ;;
    --count) count=(--count "$2"); shift ;;
    --no-record) record=0 ;;
    *) echo "usage: run.sh [--classes C,...] [--count N] [--no-record]" >&2; exit 2 ;;
  esac
  shift
done

work=${WORK:-$(mktemp -d)}
antt=${ANTT:-antt}
mkdir -p "$work"
[ -n "${SKIP_MOUNTS:-}" ] || MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs "$rattle/bootstrap/mounts/generate.sh" > /dev/null
if [ "$record" = 1 ]; then
  WORK=$work/record OUT=$work/vectors "$here/../../../../model/tests/vectors/run.sh" --no-sample --only "$classes" ${count[@]+"${count[@]}"} > /dev/null
fi

rm -rf "$work/project" && mkdir -p "$work/project"
SMALL=$small python3 -B "$here/gen.py" "$work/vectors" "$work/project" "$classes"
cd "$work/project"
status=0
"$antt" check src > "$work/check.out" 2>&1 || status=$?
grep -E "^src/.*: (TypeMismatch|Scope|[A-Za-z]+): in " "$work/check.out" | cut -c1-200 | head -20 || true
tail -1 "$work/check.out" | cut -c1-200
for c in ${classes//,/ }; do
  module=C$(python3 -c "print(\"$c\".capitalize())")
  "$antt" nf --whole "src/$module.antt" results > "$work/nf_$c.txt" 2>&1 || status=1
  python3 -B "$here/compare.py" rows.pickle "$c" "$work/nf_$c.txt" || status=1
done
echo "the work is in $work"
exit $status
