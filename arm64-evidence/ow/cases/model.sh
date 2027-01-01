#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run from the repository root in an isolated checkout on AArch64 Linux.
set -euo pipefail
out=${1:?pass a fresh absolute work directory}
[[ "$out" == /* && ! -e "$out" ]]
mkdir -p "$out/emulated"
groups=integer,memory,atomic,control,float
here=$PWD/rattle/compiler/backend/aarch64/model/tests/vectors
: "${QEMU:=qemu-aarch64}"
: "${ANTT:=antt}"
export ANTT
WORK="$out/native" OUT="$out/recording" bash "$here/run.sh" --only "$groups"
bash "$here/check.sh" --vectors "$out/recording" --classes "$groups" --work "$out/model"
"$QEMU" --version | head -1
for source in "$out/native/cases1/"*.cases; do
    group=$(basename "$source" .cases)
    timeout 90 "$QEMU" -cpu neoverse-n1 "$out/native/record" "$source" "$out/emulated/$group.tsv"
done
python3 -B "$here/verify.py" finish "$out/native/cases1" "$out/emulated" "$out/n1"
# Propagate failures, including QEMU's handling of an unaligned SP.
SKIP_MOUNTS=1 bash "$here/check.sh" --vectors "$out/n1" --classes "$groups" --work "$out/qmodel"
