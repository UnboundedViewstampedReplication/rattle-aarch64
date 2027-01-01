#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# view.sh NEW_DIRECTORY: a private copy of the committed checkout, composed for AArch64, as
# arm64-evidence/ow/theory/FiniteProcess.md describes. The checks of proofs.txt run from its rattle/.
set -euo pipefail
export LC_ALL=C
root=$(cd "$(dirname "$0")/../.." && pwd)
mkdir "${1:?pass a fresh folder}"
tree=$(realpath "$1")
git -C "$root" archive HEAD rattle antt x86-model arm64-evidence | tar -xf - -C "$tree"
cd "$tree/rattle"
bash bootstrap/mounts/generate.sh
python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model
bash ../arm64-evidence/ow/theory/view.sh
