#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Compile the existing runtime harness. Run the resulting generator on ARM64 Linux.
set -euo pipefail
root=$(cd "$(dirname "$0")/../../.." && pwd)
lib="$root/rattle/library"
arch="$root/rattle/compiler/backend/aarch64"
rt="$arch/runtime"
work=${1:?pass an empty build directory}
mkdir -p "$work"
work=$(cd "$work" && pwd)
h="$work/harness"
mkdir "$h"
cp -R "$rt/tests/native/harness/." "$h/"
cp -R "$rt/src" "$h/runtime"
cp "$h/helpers.rt" "$h/runtime/helpers.rt"
printf '\npub mod helpers;\n' >> "$h/runtime/lib.rt"
libs=core,os,access,global,alloc,heap,std
"${RATTLE:-rattle}" build --unproved --target aarch64-linux --threads 4 \
  --library-crates "$libs" --crate-name gen --output "$work/gen" \
  "core=$lib/core/src/lib.rt" "os=$lib/os/src/lib.rt,core" \
  "access=$lib/access/src/lib.rt,core,os" "global=$lib/global/src/lib.rt,core" \
  "alloc=$lib/alloc/src/lib.rt,core,global" "heap=$lib/heap/src/lib.rt,core,access,os" \
  "std=$lib/std/src/lib.rt,core,access,alloc,global,heap,os" \
  "base=$h/base/src/lib.rt,$libs" "limits=$h/limits/src/lib.rt,$libs" \
  "object=$h/object/src/lib.rt,$libs,base" \
  "a64_assembler=$arch/assembler/src/lib.rt,$libs,object,limits" \
  "runtime=$h/runtime/lib.rt,$libs,object,base,limits,a64_assembler" \
  "gen=$h/gen/src/main.rt,$libs,object,base,runtime,a64_assembler"
chmod +x "$work/gen"
