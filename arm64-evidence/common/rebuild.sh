#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# rebuild.sh UPSTREAM FIRST COMPILER
#
# Has FIRST, the compiler that reference.sh wrote, build the same compiler again, as the new file COMPILER.
# AnTT leaves 11 functions out of FIRST, most of them about floats, and FIRST stops when it reaches one. So it can't
# build every program. COMPILER lacks none.
set -euo pipefail

[[ $# == 3 ]] || { echo 'usage: rebuild.sh UPSTREAM FIRST COMPILER' >&2; exit 2; }
first=$(realpath -e "$2") compiler=$(realpath -m "$3")
[[ ! -e $compiler ]] || { echo "output exists: $compiler" >&2; exit 2; }
cd "$1"
[[ -z $(git status --porcelain) ]] || { echo "$1 has local changes" >&2; exit 2; }

cd rattle
source bootstrap/steps.sh
mkdir -p build/stage1
stage=$(mktemp -d build/rebuilt.XXXXXXXX)
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache
build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
generate_sources
bootstrap/mounts/generate.sh
compile "$first" "$stage" compiler/cli/bootstrap
link "$first" "$stage" bootstrap
install -D "$stage/bootstrap" "$compiler"
rm -rf "$stage"
sha256sum "$compiler"
