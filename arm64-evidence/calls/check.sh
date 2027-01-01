#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh [ELF]: checks the proof with no cache, then that altered ones are refused. ANTT names a built antt.
# With the ELF, on AArch64 Linux, it also compares the words with the file and runs the altered programs.
# It writes only to rattle/build, which git ignores, and to copies that it removes.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built antt executable}")
[ $# = 0 ] || elf=$(realpath "$1")
export LC_ALL=C
if [ ! -d "$here/../../rattle/build/mounts-proofs/a64_assembler" ]; then
    (cd "$here/../../rattle" && MOUNTS_EXTRA=modules-proofs MOUNTS_OUT=build/mounts-proofs bash bootstrap/mounts/generate.sh)
fi
cd "$here"
"$antt" --version
sha256sum "$antt" src/*.antt
echo "== The proof, with no cache"
log=$(mktemp)
trap 'rm -rf "$log"' EXIT
"$antt" check --no-cache src >"$log" 2>&1 || { cat "$log"; exit 1; }
sed -E 's/, in [0-9.]+ s$//' "$log"
if grep -E 'ON TRUST|^axiom |warning' "$log" >/dev/null; then echo "something was not checked"; exit 1; fi
if [ -n "${elf:-}" ]; then
    echo "== The words of the file"
    sha256sum "$elf"
    python3 -I words.py "$elf" --check
fi
echo "== Altered"
python3 -I controls.py "$antt" ${elf:+"$elf"}
