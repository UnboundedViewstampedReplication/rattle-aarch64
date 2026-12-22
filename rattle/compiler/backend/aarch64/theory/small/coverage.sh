#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# coverage.sh: the constructors of `Instruction` that the small machine can't run, because `CanExecute64`
# has no clause for them. Those that the machine leaves to the kernel are `Undefined`, `Breakpoint`
# and `Syscall`.

set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
rt=$here/../../assembler/src/instruction.rt
names=$(sed -n '/^pub enum Instruction {/,/^}/p' "$rt" | grep -oE '^    [A-Z][A-Za-z0-9]*' | tr -d ' ')
# What the clauses of `CanExecute64` name.
clauses=$(sed -n '/^CanExecute64 /,$p' "$here/src/Machine64.antt" | grep -E '^CanExecute64' | tr -c 'A-Za-z0-9\n' ' ')
for n in $names; do
  grep -qwE "$n" <<< "$clauses" || echo "$n"
done
