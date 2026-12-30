#!/bin/sh
# One false statement through replay.py. The crate proving/logic-hashes gets a function that returns 1: with the
# contract that it returns 1 it has to pass, and with the contract that it returns 2 its theorem step has to refuse it.
# Usage: plant.sh WORK STORE KIT. A STORE from an earlier run is used again.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
crate=//compiler/proving/logic-hashes:logic_hashes
source=compiler/proving/logic-hashes/src/lib.rt
[ -d "$2" ] || cp -R "$1/gen" "$2"
store=$(cd "$2" && pwd)
# The crate has no proofs/ of its own. This one only says which tactic tries the goals.
printf 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n' > "$store/plant-proofs.antt"
for claimed in 1 2; do
    cp -f "$1/gen/$source" "$2/$source"
    chmod u+w "$2/$source"
    printf '\npub fn planted() -> u8\n    ensures { result ≡ %s }\n{\n    1\n}\n' "$claimed" >> "$2/$source"
    if [ -f "$2/table.tsv" ]; then
        grep -v "^$crate	" "$2/table.tsv" > "$2/table.tmp" && mv "$2/table.tmp" "$2/table.tsv"
    fi
    RO16_KEEP=1 RO16_PROOFS="$store/plant-proofs.antt" python3 -B "$here/replay.py" "$1" "$2" "$3" "$crate"
    if [ "$claimed" = 1 ]; then
        grep -q "^$crate	pass" "$2/table.tsv" || { echo "the true contract didn't pass"; exit 1; }
    fi
done
if grep -q "^$crate	fail Theorem (refused)" "$2/table.tsv"; then
    echo "refused, as it has to be:"
    grep -A8 -m1 '^error' "$2/compiler_proving_logic-hashes:logic_hashes.log"
else
    echo "NOT refused"
    exit 1
fi
