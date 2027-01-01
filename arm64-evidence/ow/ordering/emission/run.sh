#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
export LC_ALL=C
[[ $(uname -s)-$(uname -m) == Linux-aarch64 ]] || { echo "AArch64 Linux required" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
backend=$(cd "$here/../../../../rattle/compiler/backend/aarch64" && pwd)
compiler=${RATTLE:?set RATTLE to a staged compiler}
cache=${OW_CRATES:?set OW_CRATES to the native harness crates directory}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/crates"
std=(core os access global alloc heap std)
prebuilt=("${std[@]}" base limits object a64_assembler)
for name in "${prebuilt[@]}"; do
    cp "$cache/$name".{interface,codegen-interface,object} "$work/crates/"
done
# Share the native harness's crate driver, without building or running the runtime.
source <(sed -n '/^crate() {/,/^}/p' "$backend/runtime/tests/native/run.sh")
sha256sum "$compiler"
crate assembler "$backend/virtual/src/lib.rt" "${std[@]}" object base limits a64_assembler
crate a64_encode "$backend/quick/encode/src/lib.rt" "${std[@]}" assembler object
crate probe "$here/probe.rt" "${std[@]}" a64_encode assembler object
objects=()
for name in "${prebuilt[@]}" assembler a64_encode probe; do
    objects+=("$work/crates/$name.object")
done
"$compiler" link --unproved --library-crates core,os,access,heap,global,alloc,std \
    --crate-name probe --output "$work/probe" "${objects[@]}"
"$work/probe" | tee "$work/words"
diff -u "$here/expected" "$work/words"
echo "PASS OW28 Quick scalar emission, 8 cases, 44 instruction words"
