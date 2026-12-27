#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run from the repository root, pointing RATTLE to the AArch64 compiler.
set -eu
: "${RATTLE:?set RATTLE to the compiler executable}"
out=${1:?pass an output file}
name=${2:-batches}
case "$name" in batches|edges) ;; *) exit 2 ;; esac
lib=rattle/library
"$RATTLE" build --unproved --threads 3 --crate-name cases --output "$out" \
    --library-crates core,os,access,global,alloc,heap,std \
    core="$lib/core/src/lib.rt" os="$lib/os/src/lib.rt",core \
    access="$lib/access/src/lib.rt",core,os global="$lib/global/src/lib.rt",core \
    alloc="$lib/alloc/src/lib.rt",core,global heap="$lib/heap/src/lib.rt",core,access,os \
    std="$lib/std/src/lib.rt",core,access,alloc,global,heap,os \
    cases="arm64-evidence/ow/cases/$name.rt",core,std
