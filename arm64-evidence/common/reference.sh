#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# reference.sh UPSTREAM COMPILER
#
# Builds upstream's own compiler for x86-64 Linux from its source, and writes it to the new file COMPILER.
# UPSTREAM is a clean checkout of https://github.com/anthropics/rattle at the commit that manifest.json names.
# This is the first half of upstream's bootstrap.sh: AnTT builds the compiler that has no prover and no optimizer,
# which is all that an unproved baseline build needs. It takes three hours or so, and about 4 GiB for each job.
set -euo pipefail

[[ $# == 2 ]] || { echo 'usage: reference.sh UPSTREAM COMPILER' >&2; exit 2; }
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || { echo 'the reference is x86-64 Linux' >&2; exit 2; }
compiler=$(realpath -m "$2")
[[ ! -e $compiler ]] || { echo "output exists: $compiler" >&2; exit 2; }
cd "$1"
[[ -z $(git status --porcelain) ]] || { echo "$1 has local changes" >&2; exit 2; }

cd rattle
source bootstrap/steps.sh
mkdir -p build/stage1
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache
build_antt
generate_sources
bootstrap/mounts/generate.sh
compile_with_antt build/stage1/bootstrap
require_plain_files build/stage1/bootstrap
install -D build/stage1/bootstrap "$compiler"
sha256sum "$compiler"
