#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# tree.sh OUT: makes OUT/tree from the committed checkout, for check.sh and for ../cases/check.sh: the compiler's theory for
# AArch64, as ../../loop/view.sh composes it, and two projects beside the loop's: `closed`, with the modules of ../src that
# every closed file needs, and `contract`, with those of theory and the data of answer. It takes a minute and a half.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=$(realpath "$1") tree=$(realpath "$1")/tree
bash "$here/../../loop/view.sh" "$tree" >"$out/view.log" 2>&1 || { tail -20 "$out/view.log"; exit 1; }
git -C "$here/../../.." archive HEAD arm64-evidence/dr | tar -xf - -C "$tree"
evidence=$tree/arm64-evidence
cd "$tree/rattle"
mkdir -p closed/src contract/src
for module in Pages Unwritten Fetching Launched Process Closed Canonical; do cp "$evidence/dr/src/$module.antt" closed/src/; done
cp "$evidence"/dr/contract/{theory,answer}/*.antt contract/src/
python3 -I "$evidence/dr/contract/data.py" readings "$evidence/dr/contract/answer/answer.rt" main contract/src
python3 -I "$evidence/dr/contract/project.py"
