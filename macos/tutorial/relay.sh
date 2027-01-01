#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Keep the examples and binaries in a new directory for the reader to inspect.
set -eu
test "$#" = 1 || { echo "usage: sh macos/tutorial/relay.sh NEW_DIRECTORY" >&2; exit 2; }
umask 077
mkdir -- "$1"
work=$(cd "$1" && pwd -P)
cd "$(dirname "$0")/../.."
if test -n "${RATTLE_CORE:-}"; then
    checker=$RATTLE_CORE
else
    checker=$work/antt-core
    python3 -B macos/proofs/install.py "$checker"
fi
cp macos/contracts/relay.rt "$work/relay.rt"
build_relay() {
    python3 -B macos/contracts/build_llvm.py "$work/$1.rt" --checker "$checker" \
        --cache "$work/receipts" -o "$work/$1"
}
build_relay relay
for x in 0 1; do
    for y in 0 1; do
        answer=$("$work/relay" "$x" "$y")
        test "$answer" = "$x"
        echo "x=$x y=$y output=$answer"
    done
done
# Remove one inversion. The false branch now violates the original promise.
sed 's/!(!x)/!x/' "$work/relay.rt" > "$work/broken.rt"
status=0
build_relay broken 2>"$work/error.txt" || status=$?
cat "$work/error.txt"
test "$status" = 1
test ! -e "$work/broken"
grep -Eq '^rejected: Contract\.post (IndexMismatch|TypeMismatch) for x=false, y=false, returned true, expected false$' "$work/error.txt"
# Implement the same relay with two gates and an OR, then check every input again.
sed 's/if y { x } else { !(!x) }/(x \&\& y) || (x \&\& !y)/' "$work/relay.rt" > "$work/gates.rt"
grep -Fq '(x && y) || (x && !y)' "$work/gates.rt"
build_relay gates
for x in 0 1; do
    for y in 0 1; do
        answer=$("$work/gates" "$x" "$y")
        test "$answer" = "$x"
    done
done
echo "PASS installation, relay, rejected edit and repair"
