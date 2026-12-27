#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh OUT: checks the recorded launch, then a new one of PROGRAM, and that altered ones are refused.
# Run it on AArch64 Linux with 4 KiB pages and no seccomp filter. ANTT names a built antt, and PROGRAM the
# archived cat, whose digest is below. Nothing here writes to the checkout.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
program=$(realpath "${PROGRAM:?set PROGRAM to the archived cat}")
mkdir "${1:?pass a fresh output directory}"
out=$(cd "$1" && pwd)
echo "81762d7af15d17ed351fe603dfc459ba7087c1554862abc0bbe4d5d10b6ad5b3  $program" | sha256sum --check --strict --quiet
export ANTT_CACHE_DIR=$out/cache LC_ALL=C
mkdir "$ANTT_CACHE_DIR"
bash "$here/view.sh" "$out/view"
cd "$out/view/launch"

accept() {
    sha256sum src/Observed.antt
    "$antt" check --no-cache src/Check.antt >"$out/$1.log" 2>&1 || { cat "$out/$1.log"; exit 1; }
    grep -E '^src/Check.antt: [1-9][0-9]* declaration\(s\) admitted, 0 rejected, 0 with holes' "$out/$1.log"
    if grep -E 'ON TRUST|^axiom ' "$out/$1.log"; then exit 1; fi
}
"$antt" --version
sha256sum "$antt" src/{Launch,Computed,Check}.antt
echo "== The recorded launch"
accept recorded
echo "== A new launch on Linux $(uname -r)"
mkdir "$out/run"
python3 -I "$here/capture.py" "$program" "$out/run/launch.json"
python3 -I "$here/emit.py" "$out/run/launch.json" "$program" src/Observed.antt
accept new
echo "== The new launch, altered"
python3 -I "$here/controls.py" "$antt" "$out/run/launch.json" "$program" "$out/view" "$out/controls"
