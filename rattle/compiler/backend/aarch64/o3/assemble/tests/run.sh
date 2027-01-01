#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh [SECTION...]: runs `x64_assemble` on AArch64 Linux, and compares it with x86-64.
#
# It builds `assemble_words` with Bazel (or takes the one that ASSEMBLE_WORDS names), which gives the words
# that the Rust writes for each case. `cases.py` makes the cases, puts the words in a C program that sets the
# registers, the float registers and the memory, runs it, and checks every register, every float and every
# byte that the x86-64 reference in `refx.py` wrote. It needs python3, cc (or CC), the GNU assembler and, to
# build, bazel.
#
# Sections: fused compares arith convert moves sync flow. The work goes in $WORK, by default a new directory.
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
export WORK=${WORK:-$(mktemp -d)}
mkdir -p "$WORK"
if [ -z "${ASSEMBLE_WORDS:-}" ]; then
  workspace=$(cd "$here/../../../../../.." && pwd)
  (cd "$workspace" && bazel build //compiler/backend/aarch64/o3/assemble/tests:assemble_words >&2)
  export ASSEMBLE_WORDS=$workspace/bazel-bin/compiler/backend/aarch64/o3/assemble/tests/assemble_words
fi
exec python3 -B "$here/cases.py" "$@"
