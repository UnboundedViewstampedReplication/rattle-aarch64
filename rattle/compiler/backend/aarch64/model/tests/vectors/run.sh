#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh: records the hardware vectors, on the AArch64 processor of this machine.
#
#   run.sh [--count N] [--seed S] [--only CLASS,...] [--encoding] [--no-sample]
#
# `classes.py` makes the cases, `record.c` runs each on the processor, and `verify.py` checks what came out. The
# vectors go in OUT, one file for each class, with `COUNTS.txt` and `cpu.txt`. What goes in git is the recorder
# and `sample/`, which has the first vector of each form. It needs AArch64 Linux, python3, gcc and the GNU
# assembler, and with `--encoding` also antt (on the path, or ANTT).
#
#   WORK     the build, and the cases    (default: a new directory)
#   OUT      the vectors, emptied first  (default: WORK/vectors)
#   SAMPLE   the sample                  (default: sample here; not written by a run of only a part)
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)

args=()
encoding=0
sample=1
partial=0
for a in "$@"; do
  case $a in
    --only | --count | --seed) partial=1; args+=("$a") ;;
    --encoding) encoding=1 ;;
    --no-sample) sample=0 ;;
    *) args+=("$a") ;;
  esac
done
# A run that is not the whole set (some classes, another count or seed) leaves the sample alone.
[ "$partial" = 0 ] || sample=0

WORK=${WORK:-$(mktemp -d)}
OUT=${OUT:-$WORK/vectors}
SAMPLE=${SAMPLE:-$here/sample}
instruction_rt=$here/../../../assembler/src/instruction.rt

rm -rf "$WORK/cases1" "$WORK/cases2" "$WORK/run1" "$WORK/run2" "$OUT"
mkdir -p "$WORK" "$OUT"
cd "$WORK"

gcc -O2 -static -fno-stack-protector -Wall -Wextra -o record "$here/record.c"

# The cases come from a fixed seed, so a second time must give the same ones.
python3 -B "$here/classes.py" cases1 ${args[@]+"${args[@]}"}
python3 -B "$here/classes.py" cases2 ${args[@]+"${args[@]}"} > /dev/null
diff -r cases1 cases2 > /dev/null || { echo "error: a second run made other cases" >&2; exit 1; }
echo "a second run makes the same cases"

# Each case runs twice, to see that the processor gives the same answer.
mkdir -p run1 run2
for f in cases1/*.cases; do
  c=$(basename "$f" .cases)
  ./record "$f" run1/"$c".tsv 2> /dev/null
  ./record "$f" run2/"$c".tsv 2> /dev/null
  if ! cmp -s run1/"$c".tsv run2/"$c".tsv; then
    echo "error: $c: the processor gave other answers the second time" >&2
    diff run1/"$c".tsv run2/"$c".tsv | head -6 >&2
    exit 1
  fi
done
echo "a second recording gives the same answers"

# What the vectors say they run on.
{
  echo "kernel: $(uname -srvm)"
  grep -m1 Features /proc/cpuinfo || true
  for k in "CPU implementer" "CPU architecture" "CPU variant" "CPU part" "CPU revision"; do grep -m1 "$k" /proc/cpuinfo || true; done
  echo "midr_el1: $(cat /sys/devices/system/cpu/cpu0/regs/identification/midr_el1 2> /dev/null || echo unknown)"
  echo "gcc: $(gcc --version | head -1)"
  echo "as: $(as --version | head -1)"
  echo "seed and count: ${args[*]-defaults}"
} > "$OUT/cpu.txt"

python3 -B "$here/verify.py" finish cases1 run1 "$OUT"

python3 -B "$here/verify.py" check cases1 "$OUT"
if [ "$partial" = 0 ]; then
  python3 -B "$here/verify.py" coverage "$OUT" "$instruction_rt"
fi
python3 -B "$here/verify.py" hand ./record hand | tail -3
if [ "$partial" = 0 ]; then
  python3 -B "$here/verify.py" reference "$OUT"
fi
python3 -B "$here/verify.py" counts "$OUT" > "$OUT/COUNTS.txt"
grep -E '^[a-z]+:|^total' "$OUT/COUNTS.txt"

if [ "$encoding" = 1 ]; then
  cat "$OUT"/*.tsv | grep -v '^#' | cut -f3,5 | sort -u > pairs.tsv
  bash "$here/encoding.sh" pairs.tsv
fi

if [ "$sample" = 1 ]; then
  rm -rf "$SAMPLE"
  mkdir -p "$SAMPLE"
  python3 -B "$here/verify.py" sample "$OUT" "$SAMPLE"
fi

echo "the vectors are in $OUT"
