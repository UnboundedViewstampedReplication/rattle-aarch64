#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from the AArch64 rattle/ view with the ordinary AnTT cache.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:-/tools/antt}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$here/../ow/theory/finite-process.sh" --prepare "$work/view"
cd "$work/view/bootstrap/proof"
python3 -I - <<'PY'
from pathlib import Path
import json
p=Path('antt-project.json')
config=json.loads(p.read_text())
config['name']='Darwin'
p.write_text(json.dumps(config))
PY
cp "$here"/src/*.antt src/
: > src/Lib.antt
for src in "$here"/src/*.antt; do
    name=$(basename "$src" .antt)
    if [[ $name != Lib ]]; then echo "pub mod $name" >> src/Lib.antt; fi
done
"$antt" --version
sha256sum "$antt"
for m in "$@"; do
    sha256sum "src/$m.antt"
    "$antt" check -j "${JOBS:-2}" --step-limit 400000000000 --memory-limit 9GiB "src/$m.antt"
done
