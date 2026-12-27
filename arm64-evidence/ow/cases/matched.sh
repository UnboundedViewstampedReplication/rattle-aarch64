#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run in a disposable checkout on a Linux ARM64 CPU with LSE and RCpc.
set -euo pipefail
out=${1:?pass a new absolute directory}
[[ "$out" == /* && ! -e "$out" ]]
mkdir -p "$out"/{m-native,m-qemu}
here=$PWD/arm64-evidence/ow/cases
vectors=$PWD/rattle/compiler/backend/aarch64/model/tests/vectors
: "${QEMU:=qemu-aarch64}"
: "${ANTT:=antt}"
export ANTT
if [[ -z "${SKIP_MOUNTS:-}" ]]; then
    MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs \
        bash rattle/bootstrap/mounts/generate.sh
fi
uname -srm
getconf PAGESIZE
"$QEMU" --version | head -1
sha256sum "$(command -v "$ANTT")"
gcc -O2 -static -fno-stack-protector -Wall -Wextra -o "$out/record" "$vectors/record.c"
python3 -B "$here/matched.py" "$out/inputs"
for file in "$out"/inputs/*.cases; do
    group=$(basename "$file" .cases)
    "$out/record" "$file" "$out/m-native/$group.tsv"
    timeout 90 "$QEMU" -cpu neoverse-n1 "$out/record" "$file" "$out/m-qemu/$group.tsv"
done
for output in "$out/m-native" "$out/m-qemu"; do
    python3 -B "$vectors/verify.py" finish "$out/inputs" "$output" "$output/tsv"
    python3 -B "$vectors/verify.py" check "$out/inputs" "$output/tsv"
done
python3 -uB "$here/matched_check.py" "$out"
