#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# From the Mac, try the patch on trusted libraries left by UVR's run.sh.
set -euo pipefail
[[ $# == 0 ]] || { echo "usage: bash lima-trial.sh" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)

trial() {
    set -euo pipefail
    export GIT_NO_REPLACE_OBJECTS=1 GIT_ALLOW_PROTOCOL=
    fail() { echo "lima-trial.sh: $*" >&2; exit 1; }
    app=$HOME/rattle-comparison-arm64
    pin=d2b5618580957cf53fb0bb60079857e06c39df39
    rev=$(git -C "$app" rev-parse --verify HEAD)
    echo "UVR HEAD $rev"
    [[ $rev == bc4a19a4625fec41d90e47ee6267e62730a24bd3 ]] || fail "expected UVR bc4a19a"
    entry=$(git -C "$app" ls-tree "$rev" -- rattle/vendor/rattle)
    [[ $entry == "160000 commit $pin"$'\t'rattle/vendor/rattle ]] || fail "expected Preview 1 gitlink"
    echo "UVR gitlink $pin"
    separate=$(git -C "$HOME/rattle-aarch64" rev-parse --verify HEAD 2>/dev/null || echo unavailable)
    echo "Separate ~/rattle-aarch64 HEAD $separate (compiler identity unknown)"
    [[ $(uname -s) == Linux && $(uname -m) == aarch64 && $(getconf PAGESIZE) == 4096 ]] ||
        fail "requires ARM64 Linux with 4 KiB pages"
    grep -qw atomics /proc/cpuinfo || fail "requires LSE atomics"

    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    cd "$work"
    driver=rattle/comparison-arm64/test_comparison.py
    suite=rattle/examples/uvr-core/test_uvr_core.py
    mkdir -p rattle/comparison-arm64 rattle/examples/uvr-core
    git -C "$app" cat-file blob "$rev:$driver" > "$driver"
    git -C "$app" cat-file blob "$rev:$suite" > "$suite"
    [[ $(git hash-object "$driver") == ea082b4f80e074c99295e3ee14852a4d7d57d46d ]] ||
        fail "expected the original comparison driver"
    cmp -s "$driver" "$app/$driver" || fail "working comparison driver differs from HEAD"
    echo "Applying client-abi.patch to the scratch Python driver only"
    git apply -
    [[ $(git hash-object "$driver") == c79b7f3179f4c44bdb92cc43cc28fcce5ef25ca3 ]] ||
        fail "unexpected patched driver"

    # Follow the Bazel output link once. Hash and load the same private copies.
    for lib in target/debug/libuvr.so rattle/bazel-bin/examples/uvr-core/uvr_core_lib; do
        [[ -f $app/$lib && -s $app/$lib ]] || fail "missing or empty $app/$lib"
        mkdir -p "${lib%/*}"
        cp -L "$app/$lib" "$lib"
        sha256sum "$lib"
    done
    run_tests() {
        count=$1
        shift
        python3 -IB "$@" 2>&1 | tee results.log
        grep -q "^Ran $count tests in " results.log || fail "expected $count tests"
        grep -qx OK results.log || fail "expected success without skipped tests"
    }
    run_tests 8 "$driver" "$PWD"
    run_tests 17 "$suite"
}

# Send Bash code as an argument and the patch on stdin. No port checkout in Lima.
limactl shell rattle -- bash -c "$(declare -f trial); TIMEFORMAT='Guest elapsed %3R s'; time trial" \
    < "$here/client-abi.patch"
