#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Fresh UVR crate proof. The linked C ABI library is outside this check.
set -euo pipefail
export GIT_NO_REPLACE_OBJECTS=1

fail() { echo "prove.sh: $*" >&2; exit 1; }
[[ $# == 2 ]] || fail "usage: prove.sh UVR_REPO RATTLE_REPO"
uvr=$(cd "$1" && git rev-parse --show-toplevel)
port=$(cd "$2" && git rev-parse --show-toplevel)
rev=$(git -C "$uvr" rev-parse --verify HEAD)
changes=$(git -C "$uvr" status --porcelain --untracked-files=all --ignore-submodules=none)
[[ -z $changes ]] || fail "use a clean checkout of the exact UVR commit to check"
pin=d2b5618580957cf53fb0bb60079857e06c39df39
entry=$(git -C "$uvr" ls-tree "$rev" -- rattle/vendor/rattle)
[[ $entry == "160000 commit $pin"$'\t'rattle/vendor/rattle ]] || fail "expected UVR's Preview 1 gitlink $pin"
git -C "$port" cat-file -e "$pin^{commit}" || fail "fetch Preview 1 in the port checkout"
echo "UVR $rev, Rattle $pin"
[[ $(uname -s) == Linux && $(uname -m) == aarch64 && $(getconf PAGESIZE) == 4096 ]] ||
    fail "requires ARM64 Linux with 4 KiB pages"
grep -qw atomics /proc/cpuinfo || fail "requires LSE atomics"
command -v bazel >/dev/null || fail "install Bazelisk as bazel"

scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
scratch=$(realpath "$scratch")
[[ $scratch != *[[:space:]]* ]] || fail "use a TMPDIR without spaces"
git -C "$port" archive "$pin" | tar -xf - -C "$scratch"
git -C "$uvr" archive "$rev" rattle/examples/uvr-core | tar -xf - -C "$scratch"

cd "$scratch/rattle"
unset RUN_UNDER X86_MODEL RUSTUP_TOOLCHAIN USE_BAZEL_VERSION
export RATTLE_BACKEND=aarch64 RATTLE_MUSL=aarch64-unknown-linux-musl ANTT_CACHE_DIR="$scratch/antt-cache"
./bootstrap.sh
bazel --batch --nosystem_rc --nohome_rc --bazelrc=/dev/null --output_user_root="$scratch/bazel" \
    build --define checked=off --disk_cache= --remote_cache= --noremote_accept_cached \
    //examples/uvr-core:uvr_core

# A code-only target can succeed without checking a proof.
base=bazel-bin/examples/uvr-core/uvr_core
[[ -s $base.tests.theorem && -s $base.typing ]] || fail "missing fresh UVR theorem or typing result"
sha256sum "$base.tests.theorem" "$base.typing"
echo "Checked the UVR crate at $rev with $pin"
