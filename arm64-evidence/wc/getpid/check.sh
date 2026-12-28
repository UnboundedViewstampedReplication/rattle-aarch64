#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from the AArch64 rattle/ view, as ../check.sh. Checks the process that
# asks for its ID and exits, from an empty cache, then that three altered
# versions are refused.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:-/tools/antt}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export ANTT_CACHE_DIR=$work/cache
mkdir "$ANTT_CACHE_DIR"
bash "$here/../../ow/theory/finite-process.sh" --prepare "$work/view"
project=$work/view/bootstrap/proof
python3 -I - "$project/antt-project.json" <<'PY'
from pathlib import Path
import json
import sys
p = Path(sys.argv[1])
config = json.loads(p.read_text())
config['name'] = 'Darwin'
p.write_text(json.dumps(config))
PY
rm "$project"/src/*.antt
cp "$here"/../src/*.antt "$project/src/"
for src in "$here"/../src/*.antt; do echo "pub mod $(basename "$src" .antt)"; done > "$project/src/Lib.antt"
"$antt" --version
sha256sum "$antt"
cd "$project"
run() { "$antt" check -j "${JOBS:-2}" --step-limit 4000000000 "src/$1.antt"; }
for m in SystemGate GetpidExit GetpidAllowed GetpidCases; do
    sha256sum "src/$m.antt"
    run "$m"
done
# Each alteration must be refused, on its meaning, in the altered file.
refused() {
    sed -i "$2" "src/$1.antt"
    ! cmp -s "$here/../src/$1.antt" "src/$1.antt"
    if run "$1" > refused.log 2>&1; then
        echo "error: accepted: $3" >&2; exit 1
    fi
    grep -Eq "src/$1.antt:[0-9:]* (TypeMismatch|NoProofFound|TacticRefused):" refused.log || { cat refused.log >&2; exit 1; }
    echo "refused: $3"
    cp "$here/../src/$1.antt" "src/$1.antt"
}
refused GetpidAllowed 's/ended 0 (answered found.reply.reply)))$/ended 1 (answered found.reply.reply)))/' \
    'a run that ends with status 1'
refused GetpidAllowed 's/\[ Operand.constant (integer u8) 0 \])/[ Operand.constant (integer u8) 1 ])/' \
    'a MIR program that exits with 1'
refused GetpidExit 's/0xD2800000/0xD2800020/g; s/MovZero X0 0 0/MovZero X0 1 0/g; s/mov_zero X0 0 0/mov_zero X0 1 0/g' \
    'a word that sets the status to 1'
