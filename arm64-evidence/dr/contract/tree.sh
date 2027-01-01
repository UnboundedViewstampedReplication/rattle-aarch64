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
# For the one process that answer/Killed follows: the model's plain host, and the way the compiler's own tests run a
# program on the model, under this project's names.
cp view/a64_linux_user/specs/Proofs/ValidHost.antt contract/src/PlainHost.antt
sed -E 's/\bX86User\./Rattle.a64_linux_user.specs./g
        s/\bX86\./Rattle.a64_linux_chip.specs./g
        s/Rattle\.a64_linux_user\.specs\.Proofs\.ValidHost/BoundImage.PlainHost/g' \
    compiler/backend/aarch64/linux_tests/files/lemmas/Run.antt >contract/src/Turns.antt
python3 -I "$evidence/dr/contract/project.py"
