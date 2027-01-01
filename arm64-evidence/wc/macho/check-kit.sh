#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Usage: check-kit.sh PREFIX, on an Apple Silicon Mac. The writer of the installed kit at PREFIX writes
# the program again, which has to be the file that NativeHello.antt describes. Then the kit's
# elaborator checks it against the specification, and that false claims are refused. No antt binary
# is needed.
set -euo pipefail
[ "$#" = 1 ] || { echo "usage: check-kit.sh PREFIX" >&2; exit 2; }
kit=$1
here=$(cd "$(dirname "$0")" && pwd)
refinement=$here/../../../rattle/compiler/backend/refinement
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

check() { # FOLDER
    python3 -B "$here/check_antt.py" --kit "$kit" "darwin=$1" \
        --on "RattleBehavior=$refinement/behavior/src" \
        --on "RattleInstances=$refinement/instances/src" \
        --on "RattleFunction=$refinement/function/src" \
        --rename RattleBehavior=RattleBehavior --rename RattleInstances=RattleInstances \
        --rename RattleFunction=RattleFunction --rename Darwin=darwin
}

copy() { # FOLDER
    mkdir -p "$1/specs"
    for m in MachO NativeHello NativeLayout NativeCheck NativeWriter NativeSupported; do
        cp "$here/../src/$m.antt" "$1/specs/"
    done
}

# Turns the claim `... ≡ false` of one theorem into `≡ true`.
plant() { # NAME FILE THEOREM
    copy "$work/$1"
    python3 -I - "$work/$1/specs/$2.antt" "$3" <<'PY'
import sys
path, name = sys.argv[1:]
text = open(path, encoding="utf-8").read()
start = text.index(f"\npub {name} :")
end = text.index("\nunfolding", start)
assert text[start:end].endswith("≡ false"), name
open(path, "w", encoding="utf-8").write(text[:end - len("false")] + "true" + text[end:])
PY
    if check "$work/$1" > "$work/$1.log" 2>&1; then
        echo "FAIL: the false claim $3 was accepted" >&2
        exit 1
    fi
    grep -q 'REFUSED at contracts darwin' "$work/$1.log" || { cat "$work/$1.log"; exit 1; }
    echo "refused, as it has to be: $3 claimed true"
    grep -m1 '^error' "$work/$1.log"
}

"$kit/bin/rattle-native" "$here/../../../macos/hello.rt" -o "$work/hello"
python3 -I -B "$here/native.py" check "$work/hello"
python3 -I -B "$here/signature.py" "$work/hello"

copy "$work/true"
check "$work/true"
plant shifted NativeCheck shifted_section_refused
plant past NativeCheck import_past_end_refused
plant overlap NativeWriter overlap_refused
plant short NativeCheck short_file_refused
plant name NativeCheck open_name_refused
plant library NativeCheck second_library_refused
plant signature NativeCheck signature_past_end_refused
plant flags NativeSupported flags_refused
plant command NativeSupported command_refused
plant rights NativeSupported rights_refused
plant size NativeSupported size_refused
