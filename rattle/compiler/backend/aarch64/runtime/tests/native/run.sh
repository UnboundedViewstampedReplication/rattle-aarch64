#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh: runs the routines of the AArch64 runtime twin on AArch64 Linux, as plain machine code.
#
# The twin and the assembler are compiled by rattle, with nothing proved, next to stand-ins for the
# crates that they use (`harness/`). That makes the object that the compiler would link, which
# `harness/gen` writes as assembly text. `c/` has programs that link it with GNU `as` and run it.
# This needs AArch64 Linux and the GNU toolchain.
#
# RATTLE is the compiler, by default `rattle` on the path, else stage 2 of the bootstrap. The work goes in
# $WORK, by default a new directory.
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
twin=$(cd "$here/../.." && pwd)
assembler=$(cd "$twin/../assembler" && pwd)
rattle=$(cd "$here/../../../../../.." && pwd)
compiler=${RATTLE:-$(command -v rattle || echo "$rattle/build/stage2/rattle")}
[ -x "$compiler" ] || { echo "error: there is no compiler $compiler (set RATTLE)" >&2; exit 2; }
work=${WORK:-$(mktemp -d)}

rm -rf "$work/crates" "$work/harness" "$work/stage"
mkdir -p "$work/crates"
cp -R "$here/harness" "$work/harness"
cp -R "$twin/src" "$work/harness/runtime"
cp "$work/harness/helpers.rt" "$work/harness/runtime/helpers.rt"
printf '\npub mod helpers;\n' >> "$work/harness/runtime/lib.rt"

# crate NAME ROOT DEPENDENCY..: compiles a crate, after those that it uses.
crate() {
  local name=$1 root=$2 dependency step options=()
  local common=(--library-crates core,os,access,heap,global,alloc,std --crate-name "$name")
  shift 2
  for dependency; do
    options+=(--interface "$work/crates/$dependency.interface")
    options+=(--codegen-interface "$work/crates/$dependency.codegen-interface")
  done
  for step in interface codegen-interface object; do
    "$compiler" "$step" "${common[@]}" --output "$work/crates/$name.$step" "${options[@]}" \
      $([ "$step" != object ] || echo --baseline) "$root"
  done
}

library=$rattle/library
std=(core os access global alloc heap std)
crate core "$library/core/src/lib.rt"
crate os "$library/os/src/lib.rt" core
crate access "$library/access/src/lib.rt" core os
crate global "$library/global/src/lib.rt" core
crate alloc "$library/alloc/src/lib.rt" core global
crate heap "$library/heap/src/lib.rt" core access os
crate std "$library/std/src/lib.rt" core access alloc global heap os
crate base "$work/harness/base/src/lib.rt" "${std[@]}"
crate limits "$work/harness/limits/src/lib.rt" "${std[@]}"
crate object "$work/harness/object/src/lib.rt" "${std[@]}" base
crate a64_assembler "$assembler/src/lib.rt" "${std[@]}" object limits
crate runtime "$work/harness/runtime/lib.rt" "${std[@]}" object base limits a64_assembler
crate gen "$work/harness/gen/src/main.rt" "${std[@]}" object base runtime a64_assembler
"$compiler" link --unproved --library-crates core,os,access,heap,global,alloc,std --crate-name gen \
  --output "$work/generate" "$work"/crates/{core,os,access,global,alloc,heap,std,base,limits,object,a64_assembler,runtime,gen}.object
(cd "$work/harness" && "$work/generate")

stage=$work/stage
mkdir -p "$stage/linux" "$stage/libc"
cp "$here"/c/* "$stage/"
cp "$work/harness/out/linux/all.s" "$stage/linux/all.s"
cp "$work/harness/out/libc/all.s" "$stage/libc/all.s"
cp "$work/harness/out/tests_e.c" "$stage/tests_e.c"

(cd "$stage" && bash ./build_and_run.sh)
