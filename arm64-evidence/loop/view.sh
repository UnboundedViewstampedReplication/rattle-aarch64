#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# view.sh TREE: a private copy of the committed checkout in the fresh folder TREE, composed for AArch64, with the loop's
# project in TREE/rattle/loop. It takes a minute, builds nothing with Bazel and starts from an empty cache, TREE/cache.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
: "${ANTT:?set ANTT to a built Linux antt executable}"
mkdir "${1:?pass a fresh folder}"
tree=$(realpath "$1")
export ANTT_CACHE_DIR=$tree/cache LC_ALL=C
mkdir "$ANTT_CACHE_DIR"
git -C "$root" archive HEAD rattle antt/lib antt/port antt/third_party x86-model arm64-evidence/ow/theory arm64-evidence/loop |
    tar -xf - -C "$tree"
cd "$tree/rattle"
bash bootstrap/mounts/generate.sh
python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model
bash ../arm64-evidence/ow/theory/view.sh
mkdir -p loop/src
cp ../arm64-evidence/loop/theory/*.antt loop/src/
python3 -I ../arm64-evidence/loop/project.py
