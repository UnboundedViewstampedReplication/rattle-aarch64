#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Adapted from Simon Massey's build-lib.sh in #1. Use the caller's compiler
# and a fresh workspace, including when rebuilding after a compiler change.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=${RATTLE_ROOT:-"$here/../../rattle"}
compiler=${RATTLE:-"$root/build/rattle"}
core="$root/library/core/src/lib.rt"
if [ ! -x "$compiler" ] || [ ! -f "$core" ]; then
    echo "Set RATTLE to the compiler and RATTLE_ROOT to its matching rattle source directory." >&2
    exit 2
fi
out=${OUT_DIR:-"$here/build"}
mkdir -p "$out"
tmp=$(mktemp -d "$out/fib.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT

compile() {
    action=$1
    shift
    "$compiler" "$action" --library-crates core,os,access,heap,global,alloc,std "$@"
}
compile interface --crate-name core --output "$tmp/core.rti" "$core"
compile codegen-interface --crate-name core --output "$tmp/core.rtc" "$core"
compile object --baseline --crate-name core --output "$tmp/core.rto" "$core"
compile object --baseline --crate-name fib --output "$tmp/fib.rto" \
    --interface "$tmp/core.rti" --codegen-interface "$tmp/core.rtc" "$here/src/lib.rt"
compile imports --crate-name fib --output "$tmp/imports.o" "$tmp/core.rto" "$tmp/fib.rto"
"${CC:-cc}" -shared -Wl,-z,nodelete -o "$tmp/image.so" "$tmp/imports.o" -lpthread
compile link --unproved --crate-name fib --output "$tmp/libfib.so" \
    --image "$tmp/image.so" "$tmp/core.rto" "$tmp/fib.rto"
mv "$tmp/libfib.so" "$out/libfib.so"
