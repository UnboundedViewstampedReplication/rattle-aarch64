#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified for the independent Linux ARM64 port by parasxos, 2026-12-25.
# Builds the compiler, as build/rattle.
#
#   Stage 0 is antt, which Cargo builds.
#   Stage 1 is a slow compiler with no prover, which antt builds with the reference and a proved backend.
#   Stage 2 is the whole compiler, which stage 1 builds.
#   Stage 3 is a dev build of the same, which stage 2 builds. It is fast enough to run O3.
#   Stage 4 is the same at O3, which stage 3 builds. A checked-in profile guides it; nothing is measured.
#   Stage 5 is that again, which stage 4 builds. The two have to be equal, byte for byte.
#
# Given a compiler, as in `./bootstrap.sh build/rattle`, it has that build stage 1, which is much faster.
# That compiler is then trusted, and no stage has a theorem.
#
# On an AArch64 host everything is for AArch64: steps.sh picks the backend of compiler/backend/aarch64 and the
# musl of that machine, and stage 1 uses the AArch64 stage-0 backend. That backend has only the baseline
# generator, so stage 1 is a baseline build. From stage 3 the levels are as on x86-64.

set -euo pipefail

given=${1:+$(realpath "$1")}
cd "$(dirname "$0")"
source bootstrap/steps.sh

# The AArch64 compiler would end with SIGILL, after a long build, on a processor without these atomics.
[ "$RATTLE_BACKEND" != aarch64 ] || bootstrap/check-lse.sh

rm -rf build/stage{1..5}
[ "$given" ] || rm -f build/rattle
mkdir -p build/stage{1..5}

# antt trusts its cache, and two builds that share one overwrite each other's modules.
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache

echo "Stage 0"
# With a compiler given, antt has little to do, so it isn't worth optimizing fully.
build_antt ${given:+--config profile.release.lto=false --config profile.release.codegen-units=16}
generate_sources
bootstrap/mounts/generate.sh

echo "Stage 1"
if [ "$given" ]; then
  compile "$given" build/stage1 compiler/cli/bootstrap
  link "$given" build/stage1 bootstrap
else
  compile_with_antt build/stage1/bootstrap
fi

echo "Stage 2"
compile_with_prover build/stage1/bootstrap build/stage2
build_image
link build/stage1/bootstrap build/stage2 rattle --image $image

echo "Stage 3"
optimize build/stage2/rattle build/stage3
link build/stage2/rattle build/stage3 rattle --image $image

for stage in 4 5; do
  echo "Stage $stage"
  optimize build/stage$((stage - 1))/rattle build/stage$stage -O3 --profile compiler/cli/rattle/profile.txt
  link build/stage$((stage - 1))/rattle build/stage$stage rattle --image $image
done

diff --recursive --brief build/stage4 build/stage5
install build/stage5/rattle build/rattle
echo "Stages 4 and 5 are equal. The compiler is build/rattle, and no theorem covers it."
sha256sum build/rattle
