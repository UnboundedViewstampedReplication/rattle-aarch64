#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# make.sh TREE COUNT OUT: has the small generator make the ARM64 file of the loop with COUNT rounds, as OUT/loop, in the tree
# that view.sh made, and OUT/work.tgz, which literal.py turns into the hints and pieces. It takes a minute. The files in
# theory/ are from `make.sh TREE 18446744073709551615 OUT` and `literal.py OUT/loop OUT/work.tgz theory Longest`.
# Do not run that file: it is made to outlast the machine. A count of 1000 ends at once, with status 232.
# With PROJECT=FOLDER, the program is the `value` of the module `Whole` of the project TREE/rattle/FOLDER, and COUNT is ignored.
set -euo pipefail
root=$(realpath "$1/rattle") count=$2
mkdir "$3"
out=$(realpath "$3")
export ANTT=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}") ANTT_CACHE_DIR=$(realpath "$1/cache")
export JOBS=${JOBS:-4} LC_ALL=C BOOTSTRAP=$root/bootstrap imports=$root/bootstrap/imports
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir src
python3 -I - "$root/${PROJECT:-loop}" <<'P'
import json, os, sys
folder = sys.argv[1]
project = json.load(open(folder + '/antt-project.json'))
mounts = {name: os.path.normpath(os.path.join(folder, to)) for name, to in project['mounts'].items()}
json.dump(dict(project, name='Build', mounts={**mounts, project['name']: folder}), open('antt-project.json', 'w'))
P
printf 'pub mod Whole\n' >src/Lib.antt
[ -z "${PROJECT:-}" ] || cp "$root/$PROJECT/src/Whole.antt" src/
[ -n "${PROJECT:-}" ] || cat >src/Whole.antt <<A
from RattleLoop.Countdown use crates
from RattleMachineTests.Build use usual_limits
from RattleMini.Source use Source
from RattleMiniProof.InstanceSource use source_of
abbrev pub value : Source
value = source_of usual_limits (crates $count) 0
A
: >statics # the program has none
source "$BOOTSTRAP/modules.sh"
# assemble.sh's survey, layout and pieces, with this program and segments 64 KiB apart, as mini/compute.sh does for cat.
python3 -I - "$BOOTSTRAP/assemble.sh" <<'P'
import sys
text = open(sys.argv[1]).read()
first = text.index('if [ "${RATTLE_BACKEND:-x86_64}" = x86_64 ]; then')
text = text[:first] + text[text.index('# The executable.', first):]
for old, new in [
    ('here=$(dirname "$(realpath "$0")")', 'here=$BOOTSTRAP'),
    ('source "$here/modules.sh"', 'source "$PWD/modules-mini.sh"'),
    ('text = rodata + pages(size["constant"]); data = text + pages(size["code"])',
     'text = int((rodata + pages(size["constant"]) + 65535) / 65536) * 65536; data = int((text + pages(size["code"]) + 65535) / 65536) * 65536'),
]:
    assert text.count(old) == 1, old
    text = text.replace(old, new)
open('assemble-mini.sh', 'w').write(text)
P
python3 -I "$BOOTSTRAP/aarch64/mini/resize.py" assemble-mini.sh
sed "s/--memory-limit 256GiB/--memory-limit ${MEMORY:-6GiB}/" "$BOOTSTRAP/modules.sh" >modules-mini.sh
bash assemble-mini.sh "$out/loop"
[ ! -s stubs ] || { echo "functions that were not compiled:"; cat stubs; exit 1; }
tar czf "$out/work.tgz" Count Piece* src
sha256sum "$out/loop"
