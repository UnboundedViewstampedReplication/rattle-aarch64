#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run UVR's own C ABI tests on two revisions with one restored Preview 3.
set -euo pipefail

[[ $# == 2 ]] || { echo "usage: uvr.sh RESTORED_CHECKOUT UVR_SOURCES" >&2; exit 2; }
root=$(cd "$1/rattle" && pwd)
sources=$(cd "$2" && pwd)
compiler="$root/build/rattle"
old=98589671d5661ccb28b065bcd847b5954f8e9209
new=bc4a19a4625fec41d90e47ee6267e62730a24bd3
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

verify() {
    printf '%s  %s\n' "$1" "$2" | sha256sum -c -
}
verify a091973a863e2bcfa501f8ce8255396d596642acefe4b2a058d99491007247bd "$compiler"
for rev in "$old" "$new"; do
    app="$rev/examples/uvr-core"
    mkdir -p "$app/src" "$rev/bazel-bin/examples/uvr-core"
    cp "$sources/$rev/rattle/examples/uvr-core/src/lib.rt" "$app/src/"
    cp "$sources/$rev/rattle/examples/uvr-core/test_uvr_core.py" "$app/"
    verify 3875019a62bd1f56dca0f74f184e044aed4f7d923aad6067adce863d1e864fca "$app/test_uvr_core.py"
done
verify 682fbcd54084d0f8ecd36715b2612ade3295f4750fccb9d6f73ca7463678803b "$old/examples/uvr-core/src/lib.rt"
verify 3f58c5767d2a4403a7381b18838438548668867169b706d146224541155f1c8e "$new/examples/uvr-core/src/lib.rt"

compile() {
    local action=$1
    shift
    "$compiler" "$action" --library-crates core,os,access,heap,global,alloc,std "$@"
}
deps=()
objects=()
for crate in core os access heap global alloc std; do
    echo "Building $crate"
    src="$root/library/$crate/src/lib.rt"
    args=(--crate-name "$crate" "${deps[@]}")
    compile interface "${args[@]}" --output "$crate.rti" "$src"
    compile codegen-interface "${args[@]}" --output "$crate.rtc" "$src"
    compile object --baseline "${args[@]}" --output "$crate.rto" "$src"
    deps+=(--interface "$crate.rti" --codegen-interface "$crate.rtc")
    objects+=("$crate.rto")
done

for rev in "$old" "$new"; do
    app="$rev/examples/uvr-core"
    lib="$rev/bazel-bin/examples/uvr-core/uvr_core_lib"
    echo "Building $rev"
    compile object --baseline --crate-name uvr_core "${deps[@]}" \
        --output "$rev/uvr_core.rto" "$app/src/lib.rt"
    compile imports --crate-name uvr_core --output "$rev/imports.o" "${objects[@]}" "$rev/uvr_core.rto"
    cc -shared -Wl,-z,nodelete -o "$rev/image.so" "$rev/imports.o" -lpthread
    compile link --unproved --crate-name uvr_core --output "$lib" \
        --image "$rev/image.so" "${objects[@]}" "$rev/uvr_core.rto"
    sha256sum "$lib"
    python3 -IB "$app/test_uvr_core.py" -v
done
