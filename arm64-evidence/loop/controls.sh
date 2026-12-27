#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# controls.sh TREE OUT: alters one thing at a time in copies of the loop's project in TREE, which view.sh made and check.sh
# checked, and requires a refusal at the named declaration. It takes a few minutes.
set -euo pipefail
antt=$(realpath "${ANTT:?set ANTT to the antt that checked TREE}")
out=$(realpath "$2")
cd "$1/rattle"
export ANTT_CACHE_DIR=$(realpath ../cache) LC_ALL=C
limits=(--step-limit 400000000000 --memory-limit "${MEMORY:-7GiB}")

# refuse NAME MODULE FROM TO CHECKED DECLARATION: with FROM replaced by TO, once, in MODULE, the check of CHECKED must refuse
# DECLARATION because two sides differ.
refuse() {
    local copy=altered-${1// /-} status=0
    rm -rf "$copy"
    cp -r loop "$copy"
    python3 -I - "$copy/src/$2.antt" "$3" "$4" <<'P'
import sys
path, old, new = sys.argv[1:]
text = open(path).read()
assert text.count(old) == 1, (path, old, text.count(old))
open(path, 'w').write(text.replace(old, new))
P
    "$antt" check "${limits[@]}" -j 2 "$copy/src/$5.antt" >"$out/$copy.log" 2>&1 || status=$?
    if [ "$status" = 1 ] && grep -qF "TypeMismatch: in \`$6\`" "$out/$copy.log"; then
        echo "refused   $1: $6 (TypeMismatch)"
    else
        echo "FAILED    $1: exit $status"; tail -5 "$out/$copy.log"; return 1
    fi
}
in_pairs() { wait "$1"; wait "$2"; }
refuse 'another status' Exits 'status ≡ count % 256' 'status ≡ suc count % 256' Exits ends_as_claimed & a=$!
refuse 'a counter that never falls' Countdown '(copy 0) (constant long 1)' '(copy 0) (constant long 0)' Countdown counts & b=$!
in_pairs $a $b
refuse 'status 254 for the process' Longest '((snapshot now).status ≡ exited 255)' '((snapshot now).status ≡ exited 254)' \
    Longest ends_with_255 & a=$!
refuse 'the file of 1000 rounds' Longest 'AreComputed (source usual_limits (crates longest) 0)' \
    'AreComputed (source usual_limits (crates 1000) 0)' Longest "are_the_generator's" & b=$!
in_pairs $a $b
# The first word of the loop's code, with its lowest bit changed.
word=$(sed -nE 's/^words_7_0 = \[ ([0-9]+),.*/\1/p' loop/src/LongestPieces.antt)
other=$(python3 -Ic 'import sys; print(int(sys.argv[1]) ^ 1)' "$word")
refuse 'one bit of the file' LongestPieces "words_7_0 = [ $word," "words_7_0 = [ $other," Longest "are_the_generator's"
