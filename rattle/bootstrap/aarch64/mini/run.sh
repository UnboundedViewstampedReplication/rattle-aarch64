#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# run.sh OUT [PROGRAM]: from a checkout of the repository to cat's AArch64 executable, its sha256 and the checks of the small
# backend's theorems (check.sh). Linux with GNU tools. The checkout is copied; nothing in it is written.
# ANTT is the checker to use; without it, Bazel builds the one in MODULE.bazel.
# PROGRAM is another program of tests/programs in cat's place (tried: ended); the file is still OUT/cat.
set -euo pipefail
[ $# = 1 ] || [ $# = 2 ] || { sed -n 5,8p "$0"; exit 2; }
program=${2:-cat}
mkdir -p "$1"
out=$(realpath "$1") here=$(dirname "$(realpath "$0")")
bash "$here/tree.sh"
tree=$(realpath "$here/../../..")
bazel=${BAZEL:-bazel}
cd "$tree"
python3 -I "$here/packages.py" --check
"$bazel" build @antt_src//:antt @a64_linux_model//:all
base=$("$bazel" info output_base)
model=$base/external/+a64_linux_model+a64_linux_model
export ANTT=${ANTT:-$(realpath "$tree/bazel-bin/external/+antt_src+antt_src/antt")}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$out/antt-cache} LC_ALL=C

work=$(mktemp -d "$out/tree.XXXXXX")
bash "$here/tree.sh" "$work"
bash "$here/mirbytes.sh" "$program" "$work" "$out"
cd "$work/rattle"
python3 -I "$here/compose.py" . "$model" > "$out/compose.log"
bash "$here/compute.sh" "$out" "$here"
echo "file: $out/cat"
sha256sum "$out/cat"

# check.sh is about cat alone; final.sh checks the modules that another program's last term needs.
[ "$program" = cat ] || exit 0
# The checks of the modules about cat. No theorem yet says that the file above is the one they speak of.
bash "$here/check.sh" "$out/checked"
echo "not checked: that $out/cat is what the theorems are about"
