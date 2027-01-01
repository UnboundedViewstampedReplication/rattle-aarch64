#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# AArch64 Linux with the matching staged compiler and native harness crates.
set -euo pipefail
export LC_ALL=C
[[ $(uname -s)-$(uname -m) == Linux-aarch64 ]] || { echo "AArch64 Linux required" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
backend=$(cd "$here/../../../rattle/compiler/backend/aarch64" && pwd)
compiler=${RATTLE:?set RATTLE to a staged compiler}
cache=${OW_CRATES:?set OW_CRATES to the native harness crates directory}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/crates"
std=(core os access global alloc heap std)
prebuilt=("${std[@]}" base limits object)
for name in "${prebuilt[@]}"; do
    cp "$cache/$name".{interface,codegen-interface,object} "$work/crates/"
done
# Compile the production assembler and probe with the native harness driver.
source <(sed -n '/^crate() {/,/^}/p' "$backend/runtime/tests/native/run.sh")
crate a64_assembler "$backend/assembler/src/lib.rt" "${std[@]}" object limits >&2
crate probe "$here/encode.rt" "${std[@]}" a64_assembler object >&2
objects=()
for name in "${prebuilt[@]}" a64_assembler probe; do
    objects+=("$work/crates/$name.object")
done
"$compiler" link --unproved --library-crates core,os,access,heap,global,alloc,std \
    --crate-name probe --output "$work/probe" "${objects[@]}" >&2
"$work/probe"
