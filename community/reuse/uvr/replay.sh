#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run only pairs from a trusted build. Checksums detect mixups.
set -euo pipefail
export GIT_NO_REPLACE_OBJECTS=1

fail() { echo "replay.sh: $*" >&2; exit 1; }
if [[ ${1:-} == --preview3 ]]; then
    shift
    pin=5543430c9a63f867156b78238e620887442085f1
    digest=a091973a863e2bcfa501f8ce8255396d596642acefe4b2a058d99491007247bd
else
    pin=d2b5618580957cf53fb0bb60079857e06c39df39
    digest=${PREVIEW1_SHA256:-}
fi
[[ $# == 2 ]] || fail "usage: replay.sh [--preview3] UVR_REPO PAIR_DIR"
[[ $digest =~ ^[0-9a-f]{64}$ ]] || fail "set PREVIEW1_SHA256 from the trusted compiler build"
uvr=$(git -C "$1" rev-parse --show-toplevel)
rev=$(git -C "$uvr" rev-parse --verify HEAD)
if [[ $pin == d2b5618* ]]; then
    entry=$(git -C "$uvr" ls-tree "$rev" -- rattle/vendor/rattle)
    [[ $entry == "160000 commit $pin"$'\t'rattle/vendor/rattle ]] || fail "expected UVR's Preview 1 gitlink"
fi
[[ $(uname -s) == Linux && $(uname -m) == aarch64 && $(getconf PAGESIZE) == 4096 ]] ||
    fail "requires ARM64 Linux with 4 KiB pages"
grep -qw atomics /proc/cpuinfo || fail "requires LSE atomics"

# Copy a fixed set of files. Never use paths supplied by a checksum manifest.
here=$(cd "$(dirname "$0")" && pwd)
pair=$(realpath -- "$2")
files=(libuvr.so uvr_core_lib UVR_COMMIT RATTLE_COMMIT COMPILER_SHA256)
shopt -s nullglob dotglob
entries=("$pair"/*)
[[ ${#entries[@]} == 6 ]] || fail "expected exactly six files"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
work=$(realpath "$work")
cd "$work"
for file in "${files[@]}" SHA256SUMS; do
    [[ -f $pair/$file && ! -L $pair/$file ]] || fail "missing or irregular file $file"
    cp -P -- "$pair/$file" "$file"
    [[ -s $file && ! -L $file ]] || fail "invalid copy of $file"
done
sha256sum "${files[@]}" | cmp -s - SHA256SUMS || fail "pair checksum mismatch"
printf '%s\n' "$rev" | cmp -s - UVR_COMMIT || fail "pair belongs to another UVR commit"
printf '%s\n' "$pin" | cmp -s - RATTLE_COMMIT || fail "wrong compiler revision"
printf '%s\n' "$digest" | cmp -s - COMPILER_SHA256 || fail "wrong compiler digest"

mkdir -p target/debug rattle/bazel-bin/examples/uvr-core rattle/examples/uvr-core rattle/comparison-arm64
mv libuvr.so target/debug/
mv uvr_core_lib rattle/bazel-bin/examples/uvr-core/
run_tests() {
    local test=$1
    shift
    git -C "$uvr" cat-file blob "$rev:$test" > "$test"
    # The two original revisions carry a driver for an older client ABI.
    # Restrict the adapter to that exact driver and source pair. Never edit UVR.
    if [[ $test == rattle/comparison-arm64/test_comparison.py &&
          $(git hash-object "$test") == ea082b4f80e074c99295e3ee14852a4d7d57d46d ]]; then
        case "$rev" in
            98589671d5661ccb28b065bcd847b5954f8e9209|bc4a19a4625fec41d90e47ee6267e62730a24bd3)
                echo "Applying client-abi.patch to the scratch Python driver only"
                git apply "$here/client-abi.patch" ;;
            *) fail "review the legacy comparison driver for this revision" ;;
        esac
    fi
    echo "Running $test at $rev with $pin"
    python3 -IB "$test" "$@" 2>&1 | tee results.log
    grep -Eq '^Ran [1-9][0-9]* tests? in ' results.log || fail "empty test suite"
    grep -qx OK results.log || fail "expected success without skipped tests"
}
run_tests rattle/comparison-arm64/test_comparison.py "$work"
run_tests rattle/examples/uvr-core/test_uvr_core.py
