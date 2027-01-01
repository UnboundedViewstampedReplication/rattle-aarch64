#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# mirbytes.sh PROGRAM TREE OUT: in the copy TREE of the checkout, makes proof/src/CatBytes.antt the MIR of
# //tests/programs/PROGRAM, as the build of this checkout compiles it. The modules about cat keep their names; with
# these bytes they are about PROGRAM. Nothing is done for cat, whose bytes are committed. BAZEL as in run.sh.
set -euo pipefail
[ "$1" != cat ] || exit 0
program=$1 copy=$2 out=$3
tree=$(realpath "$(dirname "$(realpath "$0")")/../../..")
bazel=${BAZEL:-bazel}
cd "$tree"
"$bazel" build --norun_validations --remote_download_outputs=all "//tests/programs/$program:$program.baseline"
"$bazel" aquery --output=jsonproto "//tests/programs/$program:$program.baseline" > "$out/aquery.json"
command=$(python3 -I "$tree/compiler/backend/aarch64/proofs/cat/mir.py" "$out/aquery.json" "$out/$program.mir")
(cd "$("$bazel" info execution_root)" && eval "$command")
python3 -I "$copy/rattle/bootstrap/aarch64/mini/mirbytes.py" "$out/$program.mir"
