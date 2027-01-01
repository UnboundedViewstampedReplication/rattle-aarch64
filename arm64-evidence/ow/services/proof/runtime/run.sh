#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
export LC_ALL=C
[[ $(uname -s)-$(uname -m) == Linux-aarch64 ]] || { echo "AArch64 Linux required" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
backend=$(cd "$here/../../../../../rattle/compiler/backend/aarch64" && pwd)
native=$backend/runtime/tests/native
compiler=${RATTLE:?set RATTLE to a staged compiler}
cache=${OW_CRATES:?set OW_CRATES to the pre-change native harness crates directory}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
std=(core os access global alloc heap std)
source <(sed -n '/^crate() {/,/^}/p' "$native/run.sh")

# Keep the old runtime, object stand-in and assembler together as a reference.
# The production path recompiles all three and uses no patched helpers.
build() {
    local work=$tmp/$1 name
    local reuse=("${std[@]}" base limits)
    if [[ $1 == old ]]; then reuse+=(object a64_assembler runtime); fi
    mkdir -p "$work/crates"
    for name in "${reuse[@]}"; do
        cp "$cache/$name".{interface,codegen-interface,object} "$work/crates/"
    done
    if [[ $1 == new ]]; then
        crate object "$native/harness/object/src/lib.rt" "${std[@]}" base
        crate a64_assembler "$backend/assembler/src/lib.rt" "${std[@]}" object limits
        crate runtime "$backend/runtime/src/lib.rt" "${std[@]}" object base limits a64_assembler
    fi
    crate gen "$here/dump.rt" "${std[@]}" object base runtime a64_assembler
    "$compiler" link --unproved --library-crates core,os,access,heap,global,alloc,std \
        --crate-name gen --output "$work/gen" \
        "$work"/crates/{core,os,access,global,alloc,heap,std,base,limits,object,a64_assembler,runtime,gen}.object
    (cd "$work" && ./gen)
}

sha256sum "$compiler" "$cache/runtime.object"
build old
build new
python3 -B "$here/compare.py" "$tmp/old" "$tmp/new"
