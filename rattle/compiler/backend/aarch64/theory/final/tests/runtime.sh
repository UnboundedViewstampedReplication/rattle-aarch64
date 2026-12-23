#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# runtime.sh COMPILER OUTPUT: writes to OUTPUT the definitions of the runtime's objects (runtime.rt), of
# this tree's crates, compiled by COMPILER, an aarch64 `rattle`. Not among them: `codegen`'s byte routines,
# which are private to it.
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
compiler=$(realpath "$1")
output=$(realpath -m "$2")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export RATTLE_BACKEND=aarch64
cd "$here/../../../../../.."
source bootstrap/steps.sh

# The table runtime's listings are generated (`generate_sources`); this needs `antt` on the PATH.
[ -f build/compiler/backend/aarch64/tables/listings/src/lib.rt ] ||
  compiler/backend/aarch64/tables/generate.sh

# The crates of the runtime and of the tables' runtime, each once, after its dependencies.
list=$( (crates compiler/backend/runtime; crates compiler/backend/abi/tables) | awk '!seen[$0]++')
libraries=$(for crate in $list; do name "$crate"; done | paste -sd,)
step() {
  nice "$1" "$4" --library-crates "$libraries" --crate-name "$(name "$3")" \
    --output "$2/$(name "$3").$4" "${@:5}"
}
for crate in $list; do
  for kind in interface codegen-interface object; do
    source_step "$compiler" "$work" "$crate" "$kind"
  done
done

options=()
for crate in $list; do
  name=$(name "$crate")
  options+=(--interface "$work/$name.interface" --codegen-interface "$work/$name.codegen-interface")
done
libraries="$libraries,dump"
"$compiler" object --library-crates "$libraries" --crate-name dump --baseline "${options[@]}" \
  --output "$work/dump.object" "$here/runtime.rt"
"$compiler" link --library-crates "$libraries" --crate-name dump --unproved --output "$work/dump" \
  "$work"/*.object
"$work/dump" > "$output"
