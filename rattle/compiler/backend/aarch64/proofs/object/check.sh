#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks the files of this folder (OVERRIDES.md), with `object`'s other specs and lemmas as
# they are. It mounts `object` as the backend's proof uses it, puts these files over x86-64's, and asks
# antt to admit each of them. Needs antt on the path. SKIP_MOUNTS=1 keeps the mounts that build/mounts
# already has.

set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
rattle=$(cd "$here/../../../../.." && pwd)
object=$rattle/compiler/backend/object
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

[ -n "${SKIP_MOUNTS:-}" ] || "$rattle/bootstrap/mounts/generate.sh"
mounts=$rattle/build/mounts

cp -rL "$mounts/object" "$work/object"
mkdir -p "$work/object/src/specs/Lemmas"
add_module() { grep -qx "pub mod $2" "$1" || echo "pub mod $2" >> "$1"; }
# The modules that this crate has and the mount may not.
cp "$object/specs/Veneers.antt" "$work/object/src/specs/Veneers.antt"
cp "$object/specs/Lemmas/Aarch64.antt" "$object/lemmas/Veneers.antt" "$work/object/src/specs/Lemmas/"
cp "$object/lemmas/Relocate.antt" "$work/object/src/specs/Lemmas/Relocate.antt"
add_module "$work/object/src/specs.antt" Veneers
add_module "$work/object/src/specs/Lemmas.antt" Aarch64
add_module "$work/object/src/specs/Lemmas.antt" Veneers
add_module "$work/object/src/specs/Lemmas.antt" Stubs
add_module "$work/object/src/specs.antt" Stubs
# The crate's constant, which the mount of its specs leaves out: `DIRECT_REACH` in the source of `machine_constants`.
reach=$(sed -n 's/^pub const DIRECT_REACH: u64 = (1 << \([0-9]*\)) - 1;.*/2 ^ \1 - 1/p' "$rattle/compiler/backend/aarch64/machine/src/lib.rt")
[ -n "$reach" ] || { echo "error: no DIRECT_REACH in machine_constants" >&2; exit 1; }
printf 'from Prim.Native.Nat use ℕ, ◌-◌, ◌^◌\n\nabbrev pub stubs-REACH : ℕ\nstubs-REACH = %s\n' "$reach" > "$work/object/src/specs/TheConstants.antt"
add_module "$work/object/src/specs.antt" TheConstants
# The overrides, over x86-64's.
rm -f "$work/object/src/specs/Stubs.antt" "$work/object/src/specs/Lemmas/Stubs.antt"
cp "$here/specs/Stubs.antt" "$work/object/src/specs/Stubs.antt"
cp "$here/lemmas/Stubs.antt" "$work/object/src/specs/Lemmas/Stubs.antt"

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
  "name": "a64_object_overrides",
  "mounts": {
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
printf 'pub mod Specs\npub mod Lemmas\n' > "$work/src/Lib.antt"
echo 'from Rattle.object.specs.Stubs use with_stubs as _with_stubs' > "$work/src/Specs.antt"
echo 'from Rattle.object.specs.Lemmas.Stubs use needs_no_stubs as _needs_no_stubs, only_grows as _only_grows, stays_empty as _stays_empty, by_stubs as _by_stubs' > "$work/src/Lemmas.antt"

(cd "$work" && antt check src > check.log 2>&1) || true
mine='(src/|object/src/specs/(Stubs|Veneers|Lemmas/(Aarch64|Veneers|Relocate|Stubs))\.antt)'
if grep -E "^$mine[^ ]*:[0-9]+:[0-9]+: [A-Za-z]+:" "$work/check.log" | grep -v ': warning:' >&2; then
  echo "error: the overrides are not admitted" >&2
  exit 1
fi
if grep -q 'not admitted in full' "$work/check.log"; then
  grep 'not admitted in full' "$work/check.log" >&2
  echo "error: a module that the overrides rest on is not admitted" >&2
  exit 1
fi
echo "the overrides of object are admitted"
