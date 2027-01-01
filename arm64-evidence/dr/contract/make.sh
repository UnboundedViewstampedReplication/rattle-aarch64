#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# make.sh TREE FOLDER SOURCE ENTRY OUT: has the small generator make the ARM64 file of the source file SOURCE with the entry
# function ENTRY, as OUT/file, and writes what the certificate needs of them to TREE/rattle/FOLDER/src. The folder is a copy of
# the project TREE/rattle/contract that check.sh makes. It takes half a minute, and nothing that it does is trusted.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(realpath "$1/rattle") folder=$2 source=$(realpath "$3") entry=$4
export ANTT=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}") ANTT_CACHE_DIR=$(realpath "$1/cache") LC_ALL=C.UTF-8
mkdir "$5"
out=$(realpath "$5") src=$root/$folder/src
python3 -I "$here/data.py" given "$source" "$entry" "$src"
(cd "$root" && "$ANTT" nf --step-limit 400000000000 "$folder/src/Lowering.antt" value) 2>"$out/lowering.log" |
    python3 -I "$here/data.py" lowered "$src"
PROJECT=$folder bash "$here/../../loop/make.sh" "$1" - "$out/made" >"$out/make.log" 2>&1 || { tail "$out/make.log"; exit 1; }
mv "$out/made/loop" "$out/file"
python3 -I "$here/../../loop/literal.py" "$out/file" "$out/made/work.tgz" "$src" ''
python3 -I "$here/data.py" given "$source" "$entry" "$src" "$out/file"
