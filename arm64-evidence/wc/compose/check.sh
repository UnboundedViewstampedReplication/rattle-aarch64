#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from the AArch64 rattle/ view, as ../check.sh. Checks the caller, `add` and the two in one simulation from an
# empty cache, then that altered versions are refused.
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
for m in Addition Following Stacked AddThree AddThreeCall AddThreeRun AddThreeSource AddThreeCaller Leaf Linked \
    LinkedExample; do
    sha256sum "src/$m.antt"
    "$antt" check -j "${JOBS:-2}" "src/$m.antt"
done
echo '== Altered'
python3 -IB "$here/wrong.py" "$antt" "$project"
