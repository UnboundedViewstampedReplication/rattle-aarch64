#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run in a prepared AArch64 rattle/ view with the ordinary AnTT cache.
set -euo pipefail
export LC_ALL=C
if [[ $# != 2 ]]; then echo "usage: $0 BEFORE AFTER" >&2; exit 2; fi
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:-/tools/antt}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$here/../../ow/theory/finite-process.sh" --prepare "$work/view"
proof="$work/view/bootstrap/proof"
echo 'pub mod Model' > "$proof/src/Lib.antt"
cp "$here/Model.antt" "$proof/src/Model.antt"
python3 -I "$here/model.py" "$1" "$2" >> "$proof/src/Model.antt"
"$antt" --version
sha256sum "$antt" "$1" "$2" "$here"/{Model.antt,model.py,model.sh}
sha256sum compiler/backend/aarch64/model/a64/src/{Step,State,Base}.antt
cd "$proof"
sha256sum src/Model.antt
echo "run_word equalities: $(grep -c '^pub case_' src/Model.antt), 13 fields per case"
"$antt" check -j "${JOBS:-2}" --step-limit 400000000000 --memory-limit 9GiB src/Model.antt
