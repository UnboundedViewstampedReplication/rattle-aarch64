#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh: runs the lowering of `virtual/src/lower.rt` on AArch64 Linux, and compares it with x86-64.
#
# `lowering_model.py` is a copy of the lowering that writes GNU assembler text. For each case in
# `cases.py`, `harness.py` builds that code into a C program that sets the registers and memory, runs
# it, and checks every register and the memory it wrote against the x86-64 reference in the same
# file. It needs python3, cc (or CC) and the GNU assembler. The work goes in $WORK, by default a new
# directory.
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
export WORK=${WORK:-$(mktemp -d)}
mkdir -p "$WORK"
exec python3 -B "$here/cases.py"
