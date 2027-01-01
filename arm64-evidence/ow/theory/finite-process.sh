#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from a disposable rattle/ prepared by view.sh. Its mounts are read only.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
view=$(pwd -P)
test -s bootstrap/proof/antt-project.json
test -s build/mounts/a64_linux_chip/src/specs/Isa.antt
test -s build/mounts/linux/src/specs/Claim.antt
if [[ $# == 2 && $1 == --prepare ]]; then
    mkdir "$2"
    work=$(realpath "$2")
elif [[ $# == 0 ]]; then
    antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
else
    echo "usage: $0 [--prepare NEW_DIRECTORY]" >&2
    exit 2
fi
cd "$work"
proof=bootstrap/proof
mkdir -p "$proof/src"
python3 -I - "$view" "$proof" <<'PY'
import json
from pathlib import Path
import sys

view, target = map(Path, sys.argv[1:])
manifest = view / 'bootstrap/proof/antt-project.json'
project = json.loads(manifest.read_text())
assert project['name'] == 'RattleMiniProof'
mounts = {k: str((manifest.parent / v).resolve()) for k, v in project['mounts'].items()}
mounts.pop('A64', None)
mounts['Rattle.a64_linux_chip'] = str(view / 'build/mounts/a64_linux_chip')
mounts['RattleLinuxDescriptors'] = str(view / 'logic/linux/descriptors')
mounts['A64'] = str(view / 'compiler/backend/aarch64/model/a64')
project['mounts'] = mounts
(target / manifest.name).write_text(json.dumps(project))
PY
touch "$proof/src/Lib.antt"
for part in finite graph samples; do
    bash "$here/$part.sh"
done
cp "$here/FiniteProcess.antt" "$proof/src/"
echo 'pub mod FiniteProcess' >> "$proof/src/Lib.antt"
if [[ $# == 2 ]]; then
    exit 0
fi
sha256sum "$antt" "$proof/src/FiniteProcess.antt" "$proof/src/Lib.antt" "$proof/src/"OW*.antt
(cd "$view" && sha256sum build/mounts/{a64_linux_chip/src/specs/Isa,a64_linux_user/src/specs/Machine/{Closed,Step},linux/src/specs/{Claim,Executable}}.antt)
cd "$proof"
"$antt" --version
"$antt" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB src/FiniteProcess.antt
