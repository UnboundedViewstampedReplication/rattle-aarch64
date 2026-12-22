#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [ANTT-ARGS]: checks the proofs about the virtual chip with `antt check src`, or one file if an
# argument names it (`check.sh src/Skeleton.antt`), in the container's copy of the tree (`rattle-sync`
# first). `check.sh nf FILE NAME` computes a value.
#
#   docker exec rattle bash -c 'cd /home/dev/tree/rattle/compiler/backend/aarch64/virtual/theory && AGENT=<name> ./check.sh'
#
# The files here import the virtual crate as `Rattle.assembler`, which the overlay gives the proof crates.
# While the overlay is off, `build/mounts-proofs/assembler` is x86-64's, so this makes a mount of the virtual
# crate in a scratch folder, $CHECK_DIR (default /home/dev/agents/$AGENT/vt): its files copied, and the
# types that `../gen/generate_types.py` writes. It is the crate as it is in this tree, so what the crate
# itself refuses (see `../check.sh`) is refused here too, in the modules that import it.
# The project is `antt-project.json` of this folder, with that mount for `Rattle.assembler`, and the
# other paths made whole. Nothing is committed from the scratch folder.
#
# Environment: AGENT (needed), CHECK_DIR, ANTT (default the release build of the container's boot tree),
# ANTT_CACHE_DIR (default /home/dev/agents/$AGENT/cache), MOUNTS (build/mounts-proofs by default).

set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../../../.." && pwd)
virtual=$(cd "$here/.." && pwd)
: "${AGENT:?set AGENT=<your name>}"
scratch=${CHECK_DIR:-/home/dev/agents/$AGENT/vt}
antt=${ANTT:-/home/dev/boot/rattle/build/cargo/release/antt}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-/home/dev/agents/$AGENT/cache}
mounts=${MOUNTS:-build/mounts-proofs}
[ -d "$root/$mounts/a64_assembler" ] || { echo "check.sh: $root/$mounts is missing: run rattle-sync" >&2; exit 2; }
mkdir -p "$scratch" "$ANTT_CACHE_DIR"

# The virtual crate as the crate named `assembler`.
rm -rf "$scratch/assembler" "$scratch/gen" "$scratch/proj"
mkdir -p "$scratch/assembler/src/specs/Lemmas" "$scratch/proj"
cp -L "$virtual"/specs/*.antt "$scratch/assembler/src/specs/"
rm -f "$scratch/assembler/src/specs/Lib.antt"
cp -L "$virtual"/specs/Lemmas/*.antt "$scratch/assembler/src/specs/Lemmas/"
cp -L "$virtual"/lemmas/*.antt "$scratch/assembler/src/specs/Lemmas/"
python3 -B "$virtual/gen/generate_types.py" "$root" "$scratch/gen" > /dev/null
cp "$scratch/gen/types.antt" "$scratch/assembler/src/types.antt"
printf 'pub mod specs\npub mod types\n' > "$scratch/assembler/src/Lib.antt"
(cd "$scratch/assembler/src/specs" && ls *.antt | sed 's/\.antt$//' | sort | sed 's/^/pub mod /') > "$scratch/assembler/src/specs.antt"

python3 -B - "$here" "$root" "$mounts" "$scratch" <<'PY'
import json, os, sys

here, root, mounts, scratch = sys.argv[1:5]

# A mounted library's own mounts, as a project file that names them by whole paths.
def whole(project_file, base):
    out = json.load(open(project_file))
    out['mounts'] = {k: os.path.normpath(os.path.join(base, v)) for k, v in out.get('mounts', {}).items()}
    return out

project = whole(f'{here}/antt-project.json', here)
# The crate named `assembler` mounts what the proofs mount: `Follows.antt` imports the AArch64 ones.
assembler = {'name': 'Mounted_assembler', 'mounts': dict(project['mounts']),
             'native-extensions': project.get('native-extensions', ['nat', 'char', 'string'])}
assembler['mounts']['Rattle.assembler'] = '.'
json.dump(assembler, open(f'{scratch}/assembler/antt-project.json', 'w'), indent=2)

project['mounts']['Rattle.assembler'] = f'{scratch}/assembler'
json.dump(project, open(f'{scratch}/proj/antt-project.json', 'w'), indent=2)
PY
# Folders, and a link for each file: antt refuses a source folder that is a link to the real one.
mkdir -p "$scratch/proj/src"
cp -rs "$here/src/." "$scratch/proj/src/"

cd "$scratch/proj"
if [ "${1:-}" = nf ]; then shift; exec "$antt" nf --whole "$@"; fi
for a in "$@"; do
  case $a in *.antt) exec "$antt" check "$@" ;; esac
done
exec "$antt" check src "$@"
