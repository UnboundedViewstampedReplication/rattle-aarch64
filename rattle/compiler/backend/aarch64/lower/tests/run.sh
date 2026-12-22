#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh [SECTION...]: runs the lowering of `x64_lower` on AArch64 Linux, and compares it with x86-64.
#
# It builds `lowering_words` with Bazel (or takes the one that LOWERING_WORDS names), which gives the words
# that `Lower` writes for each case. `cases.py` makes the cases, puts those words in a C program that sets the
# registers and memory, runs it, and checks every register and every byte that the x86-64 reference in
# `reference.py` wrote. It needs python3, cc (or CC), the GNU assembler and, to build, bazel.
#
# Sections: moves alu tests carries stack unary shifts counts products divides choices (all, with none
# named). The work goes in $WORK, by default a new directory.
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
export WORK=${WORK:-$(mktemp -d)}
mkdir -p "$WORK"
if [ -z "${LOWERING_WORDS:-}" ]; then
  workspace=$(cd "$here/../../../../.." && pwd)
  (cd "$workspace" && bazel build //compiler/backend/aarch64/lower/tests:lowering_words >&2)
  export LOWERING_WORDS=$workspace/bazel-bin/compiler/backend/aarch64/lower/tests/lowering_words
fi
exec python3 -B "$here/cases.py" "$@"
