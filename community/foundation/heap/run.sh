#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run in a fresh directory with source/ and port/ as described in README.md.
set -euo pipefail
export LC_ALL=C
ulimit -c 0
cc=${RATTLE:?Set RATTLE to the absolute path of the ARM64 Linux Preview 5 compiler}
[[ $(uname -sm) == 'Linux aarch64' ]]
[[ "$cc" = /* && -x "$cc" ]]
[[ $(git -C source rev-parse HEAD) == fcc21c23d24e5c547157d13f146538866dd5fca1 ]]
[[ $(git -C port rev-parse HEAD) == 5682cfff3f6e0c4182c35f7bc048be98712c1c17 ]]
[[ -z $(git -C source status --porcelain) && -z $(git -C port status --porcelain) ]]
sha256sum "$cc"
out="$PWD/left"
[[ ! -e "$out" && ! -L "$out" ]]
cd source/rattle
"$cc" build --unproved --threads 2 -O3 --crate-name left --output "$out" \
 --library-crates core,os,access,global,alloc,heap,std \
 core=../../port/rattle/library/core/src/lib.rt \
 os=../../port/rattle/library/os/src/lib.rt,core \
 access=../../port/rattle/library/access/src/lib.rt,core,os \
 global=../../port/rattle/library/global/src/lib.rt,core \
 alloc=../../port/rattle/library/alloc/src/lib.rt,core,global \
 heap=library/heap/src/lib.rt,core,access,os \
 std=../../port/rattle/library/std/src/lib.rt,core,access,alloc,global,heap,os \
 left=library/heap/tests/left/src/main.rt,core,heap,std
chmod +x "$out"
readelf -h "$out" | grep Machine
sha256sum "$out"
dir=library/heap/tests/left
for input in input.txt ended_input.txt; do
  "$out" < "$dir/$input" | diff -u "$dir/output.txt" -
  echo "$input matched output.txt"
done
bash "$dir/bench.sh" "$out" 15 448 2000
bash "$dir/bench.sh" "$out" 15 64 20000
bash "$dir/bench.sh" "$out" 15 4096 2000
