#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# run.sh OUT [COUNT [CASES]]: on ARM64 Linux, writes the images from the words in the proofs, runs each COUNT times, and compares
# the exit bytes with those in cases.txt, which the certificates prove. OUT is a fresh folder, and CASES the one with the table,
# by default this one with its ten cases. It needs no antt.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mkdir "${1:?pass a fresh output folder}"
out=$(realpath "$1") count=${2:-100} cases=$(realpath "${3:-$here}")
while read -r name proved digest; do
    python3 -I "$here/../../loop/literal.py" write "$cases/$name/Pieces.antt" "$out/$name"
    echo "$digest  $out/$name" | sha256sum --check --strict --quiet
    chmod +x "$out/$name"
    for run in $(seq "$count"); do
        status=0
        "$out/$name" </dev/null >"$out/written" 2>&1 || status=$?
        if [ "$status" != "$proved" ] || [ -s "$out/written" ]; then echo "FAIL $name: run $run ended with $status"; exit 1; fi
    done
    echo "PASS $name: proved $proved, and $count runs on $(uname -mr) ended with $status and wrote nothing"
done < <(grep -v '^#' "$cases/cases.txt")
