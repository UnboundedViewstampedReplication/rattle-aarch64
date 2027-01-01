#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check-fallbacks.sh COMPILER
# Builds core, std and the crates between them at O3 with COMPILER (a candidate's stage 3) and
# counts the functions left to the baseline generator. It fails if there are more than
# fallbacks.count says, or if one is left there for any reason but shared generic code, which is a
# limit of the shared lowering and not of one processor. It takes under 3 minutes.
set -euo pipefail

[ $# = 1 ] || { echo "usage: check-fallbacks.sh COMPILER" >&2; exit 2; }
rattle=$(realpath "$1")
here=$(cd "$(dirname "$0")" && pwd)
L=$here/../library
allowed=$(grep -v '^#' "$here/fallbacks.count")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
# crate NAME DEPENDENCY...: the crates below it come first, all of them.
crate() {
    local name=$1 words=() below=() it
    shift
    for it in "$@"; do
        words+=(--interface "$it.interface" --codegen-interface "$it.codegen-interface")
        below+=("$it.bodies")
    done
    local root=$L/$name/src/lib.rt library=(--crate-name "$name" --library-crates "$name")
    "$rattle" interface "${library[@]}" --output "$name.interface" "${words[@]}" "$root"
    "$rattle" codegen-interface "${library[@]}" --output "$name.codegen-interface" "${words[@]}" "$root"
    "$rattle" bodies "${library[@]}" --output "$name.bodies" "${words[@]}" "$root"
    "$rattle" object "${library[@]}" -O3 --notes --output "$name.object" "$name.bodies" ${below[@]+"${below[@]}"} \
        2> "$name.notes" || { tail -20 "$name.notes"; exit 1; }
}
crate core
crate os core
crate access core os
crate global core
crate alloc core global
crate heap core access os
crate std core access alloc global heap os
cat -- *.notes > notes

grep -E '` is left to the baseline generator' "$work/notes" | LC_ALL=C sort -u > left || true
count=$(grep -c . left || true)
echo "functions left to the baseline generator: $count, allowed $allowed"
sed -E 's/.*generator \((.*)\)$/\1/' left | sort | uniq -c
other=$(grep -v "shared code doesn't cover" left || true)
if [ "$count" -gt "$allowed" ] || [ -n "$other" ]; then
    printf '%s\n' "$other" | sed -n 1,20p
    exit 1
fi
