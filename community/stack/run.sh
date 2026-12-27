#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
export LC_ALL=C
[[ $(uname -s)-$(uname -m) == Linux-aarch64 ]] || { echo "Requires Linux on AArch64" >&2; exit 1; }
src=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -- "$work"/*; rmdir "$work"' EXIT

uname -srm
as --version | head -n 1
gcc -std=c11 -O2 -Wall -Wextra -Werror "$src/check.c" "$src/stores.S" -o "$work/check"
for fn in direct indirect; do
    objdump -d --disassemble="$fn" "$work/check" | awk '/[[:space:]](stur|sub|str)[[:space:]]/ {print}'
done

echo 'stur x1, [x29, #-264]' > "$work/invalid.s"
if as "$work/invalid.s" -o "$work/invalid.o" 2>"$work/error"; then
    echo "FAIL assembler accepted direct STUR at -264" >&2
    exit 1
fi
cat "$work/error"
grep -Eq 'out of range|range -256 to 255' "$work/error"
echo "PASS assembler rejected direct STUR at -264"
"$work/check"
