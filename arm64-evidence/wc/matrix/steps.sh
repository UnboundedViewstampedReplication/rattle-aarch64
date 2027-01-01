#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run in a prepared AArch64 rattle/ view with the ordinary AnTT cache.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
wcdir=$(dirname "$here")
antt=$(realpath "${ANTT:-/tools/antt}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$wcdir/../ow/theory/finite-process.sh" --prepare "$work/view"
proof="$work/view/bootstrap/proof"
printf 'pub mod Model\npub mod Steps\n' > "$proof/src/Lib.antt"
cp "$wcdir/oracle/Model.antt" "$proof/src/Model.antt"
python3 -IB "$here/steps.py" > "$proof/src/Steps.antt"
test "$(grep -c '^pub step_' "$proof/src/Steps.antt")" = 35
"$antt" --version
sha256sum "$antt" "$wcdir"/records/{before,after}.txt "$wcdir"/oracle/{Model.antt,model.py}
sha256sum "$here"/steps.{py,sh} compiler/backend/aarch64/model/a64/src/{Step,State,Base}.antt
cd "$proof"
sha256sum src/Steps.antt
echo "35 run_word equalities, 34 hardware records and 1 hand-derived SUB underflow, 13 fields each"
"$antt" check -j "${JOBS:-2}" --step-limit 400000000000 --memory-limit 9GiB src/Steps.antt 2>&1 | tee "$work/status"
grep -Fq 'src/Steps.antt: 35 declaration(s) admitted, 0 rejected, 0 with holes' "$work/status"
