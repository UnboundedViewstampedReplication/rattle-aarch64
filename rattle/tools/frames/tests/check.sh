#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified for the independent Linux ARM64 port by parasxos, 2026-12-25.
# check.sh COPY: checks what `frames` printed for the program in this folder.
set -euo pipefail
export DEBUGINFOD_URLS=

# A distribution may have only binutils, whose addr2line reads inlined frames too.
addr2line=$(command -v llvm-addr2line || echo addr2line)
if readelf --file-header "$1" | grep -q AArch64 && ! command -v llvm-dwarfdump > /dev/null; then
  echo "check.sh: no llvm-dwarfdump, so the DWARF isn't verified" >&2
else
  llvm-dwarfdump --verify --quiet "$1"
fi

# x86-64 has a constant in the instruction that uses it. AArch64 loads one into a register, low half first.
if readelf --file-header "$1" | grep -q AArch64; then
  uses='s/^ *([0-9a-f]+):\s+mov\s+[wx][0-9]+, #0x(c00[0-9])\b.*/0xab\2 0x\1/p'
else
  uses='s/^ *([0-9a-f]+):.*\$(0xabc00.),.*/\2 0x\1/p'
fi

objdump --disassemble --no-show-raw-insn "$1" | sed -En "$uses" |
  while read -r constant address; do
    echo "$constant $("$addr2line" --exe "$1" --functions --inlines "$address" | sed -n '1~2 s/.*:://p' | paste -sd ' ')"
  done | LC_ALL=C sort -u | diff "$(dirname "$0")/stacks" -
