#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# build.sh SOURCE NEW_DIRECTORY
#
# Builds the ARM64 Linux compiler, with its command line, from the clean checkout SOURCE: stages 0 to 3
# of bootstrap.sh, with no proofs. Then the library crates, as Bazel ships them, into NEW_DIRECTORY/built,
# beside the compiler, its antt and the generated sources. Stages 4 and 5, the O3 builds of the compiler, are not made.
set -euo pipefail

[[ $# == 2 ]] || { echo 'usage: build.sh SOURCE NEW_DIRECTORY' >&2; exit 2; }
[[ $(uname -s) == Linux && $(uname -m) == aarch64 ]] || { echo 'this builds on ARM64 Linux' >&2; exit 2; }
out=$(realpath -m "$2")
[[ ! -e $out ]] || { echo "output exists: $out" >&2; exit 2; }
cd "$1/rattle"
[[ -z $(git status --porcelain) ]] || { echo "$1 has local changes" >&2; exit 2; }

export RATTLE_BACKEND=aarch64 RATTLE_MUSL=aarch64-unknown-linux-musl
source bootstrap/steps.sh
bootstrap/check-lse.sh
mkdir -p build/stage{1,2,3}
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache

echo "Stage 0"
build_antt
generate_sources
bootstrap/mounts/generate.sh
echo "Stage 1"
compile_with_antt build/stage1/bootstrap
echo "Stage 2"
compile_with_prover build/stage1/bootstrap build/stage2
build_image
link build/stage1/bootstrap build/stage2 rattle --image "$image"
echo "Stage 3"
optimize build/stage2/rattle build/stage3
link build/stage2/rattle build/stage3 rattle --image "$image"
require_plain_files build/stage3/rattle
# For the seeded build: the compiler that wrote stage 3, its image, and each crate's saved MIR and object.
mkdir -p "$out/bodies" "$out/objects"
for file in build/stage3/*.bodies; do
  cp "$file" "$out/bodies/$(basename "$file" .bodies).rtb"
done
cp build/stage3/*.object "$out/objects/"
install -D build/stage2/rattle "$out/stage2"
install -D "$image" "$out/image"

install -D build/stage3/rattle "$out/rattle"
install -D build/cargo/release/antt "$out/antt"
mkdir "$out/built" "$out/generated"
for file in compiler/backend/aarch64/tables/listings compiler/proving/logic-hashes; do
  install -D -m 644 "build/$file/src/lib.rt" "$out/generated/build/$file/src/lib.rt"
done

echo "Library"
crates="core os access heap global alloc std"
declare -a below=() bodies=()
for crate in $crates; do
  crate_step() { "$out/rattle" "$1" --library-crates core,os,access,heap,global,alloc,std --crate-name "$crate" "${@:2}"; }
  root=$PWD/library/$crate/src/lib.rt
  lib=$out/built/$crate
  crate_step interface "${below[@]}" --codegen-output "$lib.rtc" --output "$lib.rti" "$root"
  crate_step bodies "${below[@]}" --export-output "$lib.rtg" --output "$lib.rtb" "$root"
  crate_step object -O3 --output "$lib.rto" "$lib.rtb" "${bodies[@]}"
  cp "$lib.rto" "$lib.rts"
  below+=(--interface "$lib.rti" --codegen-interface "$lib.rtc")
  bodies+=("$lib.rtb")
done
sha256sum "$out/rattle"
