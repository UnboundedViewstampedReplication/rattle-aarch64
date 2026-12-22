#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh [CASES]: builds and runs the encoder's checks, on AArch64 Linux. It writes src/semantics.rt
# with `semantics.py rust`, builds `//compiler/backend/aarch64/quick/encode/tests:cases` with Bazel (the
# workspace above this folder), which writes the code of each case, and then runs the three checks on it.
# With CASES, the program that it builds, it only runs the checks (after writing semantics.rt, which
# that program must have been built with).
# It needs AArch64 Linux, bazel (not with CASES), python3, gcc, and the GNU assembler, linker and objcopy
# for aarch64 (AS, LD, OBJCOPY may name them).
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
workspace=$(cd "$here/../../../../../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

python3 "$here/semantics.py" rust
if [ $# -ge 1 ]; then
  cases=$1
else
  (cd "$workspace" && bazel build //compiler/backend/aarch64/quick/encode/tests:cases)
  cases=$workspace/bazel-bin/compiler/backend/aarch64/quick/encode/tests/cases
fi

"$cases" > "$work/cases.out"
python3 "$here/check.py" "$here/cases.tsv" "$work/cases.out"
python3 "$here/run.py" "$work/cases.out" "$here/runs.tsv"
python3 "$here/semantics.py" run "$work/cases.out"
