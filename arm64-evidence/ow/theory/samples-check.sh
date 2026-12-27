#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Replay the typed lifting theorem and kernel pin lemmas independently.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
out=${1:?pass a fresh output directory}
mkdir "$out"
out=$(realpath "$out")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$root"
rev=$(git rev-parse HEAD)
echo "$rev" | tee "$out/revision"
git archive "$rev" rattle antt/lib antt/port antt/third_party x86-model \
    arm64-evidence/ow/theory arm64-evidence/ow/ordering/{atomic,fragment}/src |
    tar -xf - -C "$work"
here=$work/arm64-evidence/ow/theory
cd "$work/rattle"
export ANTT_CACHE_DIR="$work/empty" LC_ALL=C
mkdir "$ANTT_CACHE_DIR"
bash bootstrap/mounts/generate.sh >"$out/generate.log" 2>&1
python3 compiler/backend/aarch64/model/a64-linux/generate.py ../model >>"$out/generate.log" 2>&1
bash "$here/view.sh" >"$out/view.log" 2>&1
for part in finite graph samples; do bash "$here/$part.sh"; done
python3 -I bootstrap/aarch64/mini/onelib.py >>"$out/view.log" 2>&1
"$antt" --version | tee "$out/check.log"
sha256sum "$antt" bootstrap/proof/src/{Pins,Samples,OW*}.antt | tee -a "$out/check.log"
for file in Pins Samples; do
    "$antt" check --step-limit 400000000000 --memory-limit 11GiB -j "${JOBS:-7}" --no-cache \
        "bootstrap/proof/src/$file.antt" 2>&1 | tee -a "$out/check.log"
    grep -Eq "$file.antt: [1-9][0-9]* declaration.* 0 rejected, 0 with holes" "$out/check.log"
done
if grep -E 'ON TRUST|[1-9][0-9]* with holes|^axiom ' "$out/check.log"; then exit 1; fi
