#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# build.sh OUT: compiles main.rt and the library from source. RATTLE names a built compiler, on AArch64 Linux.
# Paths are from the root of the checkout, since the file names them where a panic would.
set -euo pipefail
rattle=$(realpath "${RATTLE:?set RATTLE to a built rattle executable}")
out=$(realpath "${1:?pass a file to write}")
cd "$(dirname "$0")/../.."
l=rattle/library
# With no fuel for inlining, the four calls stay calls. The default would compute the result.
"$rattle" build --unproved --fuel 0 --crate-name calls --output "$out" \
    --library-crates core,os,access,heap,global,alloc,std \
    core=$l/core/src/lib.rt os=$l/os/src/lib.rt,core access=$l/access/src/lib.rt,core,os \
    heap=$l/heap/src/lib.rt,core,os,access global=$l/global/src/lib.rt,core alloc=$l/alloc/src/lib.rt,core,global \
    std=$l/std/src/lib.rt,core,os,access,heap,global,alloc \
    calls=arm64-evidence/calls/main.rt,core,std
sha256sum "$out"
