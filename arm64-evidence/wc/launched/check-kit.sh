#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Usage: check-kit.sh PREFIX, on an Apple Silicon Mac. The elaborator of the installed kit at PREFIX
# checks the writer and the launch record, and refuses the claim that a writable code segment loads.
# No antt binary is needed and no program is run.
set -euo pipefail
[ "$#" = 1 ] || { echo "usage: check-kit.sh PREFIX" >&2; exit 2; }
kit=$1
here=$(cd "$(dirname "$0")" && pwd)
refinement=$here/../../../rattle/compiler/backend/refinement
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

check() { # FOLDER
    python3 -B "$here/../macho/check_antt.py" --kit "$kit" "darwin=$1" \
        --on "RattleBehavior=$refinement/behavior/src" \
        --on "RattleInstances=$refinement/instances/src" \
        --on "RattleFunction=$refinement/function/src" \
        --rename RattleBehavior=RattleBehavior --rename RattleInstances=RattleInstances \
        --rename RattleFunction=RattleFunction --rename Darwin=darwin
}

copy() { # FOLDER
    mkdir -p "$1/specs"
    for m in MachO MachORead MachOWrite NativeHello NativeLayout NativeCheck NativeSupported \
        MachOSupported; do
        cp "$here/../src/$m.antt" "$1/specs/"
    done
}

copy "$work/true"
check "$work/true"

copy "$work/false"
python3 -I - "$work/false/specs/MachOWrite.antt" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
old = "→ load (written 7 l body) ≡ none"
assert old in text
new = "→ load (written 7 l body) ≡ some (loaded l)"
open(path, "w", encoding="utf-8").write(text.replace(old, new))
PY
if check "$work/false" > "$work/false.log" 2>&1; then
    echo "FAIL: a writable code segment was accepted" >&2
    exit 1
fi
grep -q 'REFUSED at contracts darwin' "$work/false.log" || { cat "$work/false.log"; exit 1; }
echo "refused, as it has to be: a writable code segment loads"
grep -m1 '^error' "$work/false.log"

# The writer without one of its checks no longer proves what it says of an accepted file.
copy "$work/unchecked"
python3 -I - "$work/unchecked/specs/MachOWrite.antt" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
old = "cond (eqb (l.entry % 4) 0)\n"
assert old in text
open(path, "w", encoding="utf-8").write(text.replace(old, "cond true\n", 1))
PY
if check "$work/unchecked" > "$work/unchecked.log" 2>&1; then
    echo "FAIL: the writer without the check of the entry was accepted" >&2
    exit 1
fi
grep -q 'REFUSED at contracts darwin' "$work/unchecked.log" || { cat "$work/unchecked.log"; exit 1; }
echo "refused, as it has to be: the writer without the check of the entry"
grep -m1 '^error' "$work/unchecked.log" | cut -c1-200
