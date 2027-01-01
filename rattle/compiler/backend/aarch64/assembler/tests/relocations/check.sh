#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks Relocations.antt of theory/processor, which says that what the linker fills in for a `b`, a `bl`, an `adrp`
# and an `add` is what the spec encodes for the distance, and that the veneer is three encoded
# instructions. Needs antt on the path (or ANTT). SKIP_MOUNTS=1 keeps the mounts that build/mounts already has.

set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
rattle=$(cd "$here/../../../../../.." && pwd)
object=$rattle/compiler/backend/object
antt=${ANTT:-antt}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

[ -n "${SKIP_MOUNTS:-}" ] || "$rattle/bootstrap/mounts/generate.sh"
mounts=$rattle/build/mounts

# The mount of `object` has the modules that the backend's proof uses. This one adds those of the
# AArch64 fields, with a copy of the files so that antt finds them as modules of `Rattle.object`.
cp -rL "$mounts/object" "$work/object"
mkdir -p "$work/object/src/specs/Lemmas"
cp "$object/specs/Veneers.antt" "$work/object/src/specs/Veneers.antt"
cp "$object/specs/Lemmas/Aarch64.antt" "$object/lemmas/Veneers.antt" "$work/object/src/specs/Lemmas/"
add_module() { grep -qx "pub mod $2" "$1" || echo "pub mod $2" >> "$1"; }
add_module "$work/object/src/specs.antt" Veneers
add_module "$work/object/src/specs/Lemmas.antt" Aarch64
add_module "$work/object/src/specs/Lemmas.antt" Veneers

cat > "$work/object/antt-project.json" <<END
{
  "name": "Mounted_object",
  "mounts": {
    "Rattle.object": ".",
    "Rattle.base": "$mounts/base",
    "Rattle.limits": "$mounts/limits",
    "RattleIntegers": "$rattle/logic/semantics/integers",
    "RattleLemmas": "$rattle/compiler/lemmas",
    "native": "$rattle/antt/lib/native",
    "std": "$rattle/antt/lib"
  },
  "native-extensions": ["nat", "char", "string"]
}
END

mkdir -p "$work/src"
cat > "$work/antt-project.json" <<END
{
  "name": "a64_relocations_test",
  "mounts": {
    "Rattle.a64_assembler": "$mounts/a64_assembler",
    "Rattle.base": "$mounts/base",
    "Rattle.limits": "$mounts/limits",
    "Rattle.object": "$work/object",
    "RattleIntegers": "$rattle/logic/semantics/integers",
    "RattleLemmas": "$rattle/compiler/lemmas",
    "native": "$rattle/antt/lib/native",
    "std": "$rattle/antt/lib"
  },
  "native-extensions": ["nat", "char", "string"]
}
END
echo 'pub mod Relocations' > "$work/src/Lib.antt"
cp "$here/../../../theory/processor/src/Relocations.antt" "$work/src/Relocations.antt"

# Importing the lemma files checks them too. The other lemmas of `object` are not this script's concern.
cat >> "$work/src/Lib.antt" <<END
pub mod Fields
pub mod Veneers
END
echo 'from Rattle.object.specs.Lemmas.Aarch64 use fill-sets as _fill_sets' > "$work/src/Fields.antt"
echo 'from Rattle.object.specs.Lemmas.Veneers use veneering_ends as _veneering_ends' > "$work/src/Veneers.antt"

# Its exit status also says whether `object`'s lemmas of `Relocate` are all admitted, which is not this
# script's concern. So it looks for refusals in the files that are.
(cd "$work" && "$antt" check src > check.log 2>&1) || true
mine='(src/|object/src/specs/(Veneers|Lemmas/(Aarch64|Veneers))\.antt)'
if grep -E "^$mine[^ ]*:[0-9]+:[0-9]+: [A-Za-z]+:" "$work/check.log" | grep -v ': warning:' >&2; then
  echo "error: the relocation fields don't agree with the encoding spec" >&2
  exit 1
fi
if ! grep -qE '^src/Relocations.antt: 11 declaration\(s\) admitted($|[ ,(])' "$work/check.log" ||
  grep -qE '^src/Relocations.antt: .*, [1-9][0-9]* rejected' "$work/check.log"; then
  cat "$work/check.log" >&2
  echo "error: Relocations.antt is not admitted whole" >&2
  exit 1
fi
echo "the relocation fields agree with the encoding spec"
