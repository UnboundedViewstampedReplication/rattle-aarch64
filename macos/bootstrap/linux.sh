#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Produce the data needed by mac.py. Run from a dedicated Linux ARM64 checkout.
set -euo pipefail

die() { echo "bootstrap: $*" >&2; exit 1; }
[[ $# == 1 || $# == 2 ]] || die 'usage: linux.sh NEW_HANDOFF_DIRECTORY [LINUX_COMPILER]'
[[ $(uname -s) == Linux && $(uname -m) == aarch64 ]] || die 'requires Linux on AArch64'
[[ $(getconf PAGESIZE) == 4096 ]] || die 'requires a 4 KiB page kernel'
dest=$(realpath -m "$1")
[[ ! -e $dest && ! -L $1 ]] || die "output exists: $1"
seed=
if [[ $# == 2 ]]; then
    seed=$(realpath -e "$2")
    [[ -f $seed && -x $seed ]] || die 'expected an executable Linux compiler'
fi
here=$(cd "$(dirname "$0")" && pwd -P)
cd "$here/../../rattle"
[[ $PWD != *[[:space:]]* ]] || die 'bootstrap scripts require a checkout path without spaces'
export RATTLE_BACKEND=aarch64 RATTLE_MUSL=aarch64-unknown-linux-musl
unset X86_MODEL MOUNTS_EXTRA MOUNTS_OUT RUN_UNDER
source bootstrap/steps.sh
bootstrap/check-lse.sh
mkdir -p build
work=$(mktemp -d build/mac-stage.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
export ANTT_CACHE_DIR=$PWD/$work/antt-cache
mkdir "$work/first" "$work/second"

echo 'Building AnTT and generating compiler sources'
if [[ -n $seed ]]; then
    build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
else
    build_antt
fi
generate_sources
bootstrap/mounts/generate.sh

# The initial compiler need not support macOS. We use it only to produce a
# freestanding Linux compiler from the bootstrap CLI in this checkout.
first=$work/first/bootstrap
if [[ -n $seed ]]; then
    echo 'Using trusted Linux seed'
    sha256sum "$seed"
    compile "$seed" "$work/first" compiler/cli/bootstrap
    link "$seed" "$work/first" bootstrap
else
    echo 'Building the first compiler from source via AnTT'
    compile_with_antt "$first"
fi
require_plain_files "$first"

# The same CLI rebuilt with the baseline backend. Use the rebuilt executable
# for both Mac links. No musl image, hosted Rust FFI or optimizer is required.
stage=$work/second
echo 'Rebuilding the bootstrap CLI and library with the baseline backend'
compile "$first" "$stage" compiler/cli/bootstrap
link "$first" "$stage" bootstrap
compiler=$stage/bootstrap
echo 'Writing compiler assembly'
step "$compiler" "$stage" bootstrap link --unproved --target aarch64-macos "$stage"/*.object
require_plain_files "$stage/bootstrap.link"
python3 -B "$here/handoff.py" "$stage" "$dest" "${seed:-$first}"
