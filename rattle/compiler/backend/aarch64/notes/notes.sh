#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Checks both notes of an AArch64 verdict: none for a program that the backend's theorem covers, also with a call that
# it leaves out in code that `main` doesn't reach, and the call's name for a program that reaches one. Only the standard
# library declares system calls, so the programs call one through `std`.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
# BUILD.bazel's `library` lists the standard library's built files, with their paths from the runfiles' root.
root=$(realpath -s "$(dirname "$0")/../../../..")
list=$(realpath -s "$(dirname "$0")")/library
work=$1
shift
logic=(--untracked --logic-hashes "$(realpath -s "$LOGIC_HASHES")")
while (($# > 1)); do
    logic+=(--logic "$1=$(realpath -s "$2")")
    shift 2
done
mapfile -t interfaces < <(sed "s|^|--interface\n$root/|" "$list.interfaces")
mapfile -t contracts < <(sed "s|^|--contracts\n$root/|" "$list.contracts")
mapfile -t theorems < <(sed "s|^|$root/|" "$list.theorems")
mkdir -p "$work"
cd "$work"

# step STEP NAME ARGUMENT..., for the program NAME.rt.
step() {
    "$rattle" "$1" --crate-name "$2" --threads 8 --output "$2.$1" "${logic[@]}" --checked-logic std.logic "${@:3}"
}

"$rattle" logic --crate-name std --threads 8 --output std.logic "${logic[@]}"

# note NAME BODY...: the verdict's notes on a program with this text, in NAME.note.
note() {
    printf '%s\n' "${@:2}" > "$1.rt"
    step theorem "$1" "${interfaces[@]}" "${contracts[@]}" "$1.rt"
    step verdict "$1" "${theorems[@]}" "$1.theorem" 2> "$1.note" || { cat "$1.note"; exit 1; }
}

# covered NAME: the verdict on that program says nothing of a theorem that leaves it out.
covered() {
    if grep -F 'no theorem covers' "$1.note"; then exit 1; fi
}

note plain 'fn main() -> u8 { 0 }'
covered plain

note dead '#[unconfined]' 'fn unused() { let _ = std::os::linux::getpgrp(); }' 'fn main() -> u8 { 0 }'
covered dead

note reached '#[unconfined]' 'fn main() -> u8 { let _ = std::os::linux::getpgrp(); 0 }'
grep -qF 'no theorem covers this executable: it calls `getpgrp`' reached.note
