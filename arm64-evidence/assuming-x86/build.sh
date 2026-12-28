#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# build.sh SOURCE COMPILER
#
# Builds the compiler, with its prover and command line, from the clean checkout SOURCE on x86-64 Linux,
# and writes it to the new file COMPILER. These are stages 0 to 3 of bootstrap.sh: AnTT builds a first
# compiler, which builds the whole one, which builds itself once more as a dev build. Stages 4 and 5, the
# O3 builds that have to be equal, are not made.
set -euo pipefail

[[ $# == 2 ]] || { echo 'usage: build.sh SOURCE COMPILER' >&2; exit 2; }
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || { echo 'this builds on x86-64 Linux' >&2; exit 2; }
compiler=$(realpath -m "$2")
[[ ! -e $compiler ]] || { echo "output exists: $compiler" >&2; exit 2; }
cd "$1/rattle"
[[ -z $(git status --porcelain) ]] || { echo "$1 has local changes" >&2; exit 2; }

source bootstrap/steps.sh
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
install -D build/stage3/rattle "$compiler"
sha256sum "$compiler"
