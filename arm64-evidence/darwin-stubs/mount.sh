#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# mount.sh FOLDER: writes FOLDER/a64_assembler, the assembler's specification of its encoder as a crate of
# specifications alone: `Encoding`, `Instructions`, and the types of src/instruction.rt as
# bootstrap/mounts/generate.sh writes them, which here are a module of the specifications.
set -euo pipefail
root=$(cd "$(dirname "$0")/../../rattle" && pwd)
crate=$root/compiler/backend/aarch64/assembler
out=$1/a64_assembler
mkdir -p "$out"
# The one line of types.awk that macOS's awk doesn't read without parentheses.
sed 's/kind\[name\] == "enum" ? "data" : "record"/(kind[name] == "enum" ? "data" : "record")/' \
    "$root/bootstrap/mounts/types.awk" > "$1/types.awk"
{
    printf 'from Prim.Native.Nat use ℕ\nfrom RattleIntegers.Integer use ℤ\nfrom std.Bool use Bool\nfrom std.List use List\n'
    { echo '#file instruction-. .*'; cat "$crate/src/instruction.rt"; } | awk -f "$1/types.awk"
} > "$out/types.antt"
for module in Encoding Instructions; do
    sed 's/Rattle\.a64_assembler\.types/Rattle.a64_assembler.specs.types/g' "$crate/specs/$module.antt" > "$out/$module.antt"
done
