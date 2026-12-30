#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build the trusted local compiler once. Keep only the executable and its notices.
set -euo pipefail
export GIT_NO_REPLACE_OBJECTS=1

fail() { echo "seed.sh: $*" >&2; exit 1; }
pin=d2b5618580957cf53fb0bb60079857e06c39df39
if [[ ${1:-} == --preview3 ]]; then
    shift
    pin=5543430c9a63f867156b78238e620887442085f1
fi
[[ $# == 1 && -n $1 ]] || fail "usage: seed.sh [--preview3] NEW_CACHE"
[[ ! -e $1 && ! -L $1 ]] || fail "choose a new cache directory"
[[ $(uname -s) == Linux && $(uname -m) == aarch64 && $(getconf PAGESIZE) == 4096 ]] ||
    fail "requires ARM64 Linux with 4 KiB pages"
grep -qw atomics /proc/cpuinfo || fail "requires LSE atomics"
port=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
cache=$(realpath -m "$1")
stage=$(mktemp -d "$(dirname "$cache")/.seed.XXXXXXXX")
scratch=
trap 'rm -rf -- "$stage" "$scratch"' EXIT
scratch=$(mktemp -d)
scratch=$(realpath "$scratch")
[[ $scratch != *[[:space:]]* ]] || fail "use a TMPDIR without spaces"
git -C "$port" archive "$pin" | tar -xf - -C "$scratch"

cd "$scratch/rattle"
unset RUN_UNDER X86_MODEL RUSTUP_TOOLCHAIN
export RATTLE_BACKEND=aarch64 RATTLE_MUSL=aarch64-unknown-linux-musl
# Both pinned bootstraps compare stages 4 and 5 before installing build/rattle.
./bootstrap.sh
digest=$(sha256sum < build/rattle)
digest=${digest%% *}
if [[ $pin == 5543430c9* ]]; then
    [[ $digest == a091973a863e2bcfa501f8ce8255396d596642acefe4b2a058d99491007247bd ]] ||
        fail "Preview 3 compiler digest differs from the release ($digest)"
fi
# Preview 1 assumes x86. Use the ARM64 collector with the pinned Cargo.lock.
git -C "$port" show HEAD:rattle/bootstrap/notices.sh > bootstrap/locked-notices.sh
bash bootstrap/locked-notices.sh
[[ -s build/notices/README.md ]] || fail "missing compiler notices"
install -m 755 build/rattle "$stage/rattle"
cp -R build/notices "$stage/"
mv -Tn "$stage" "$cache"
[[ ! -e $stage ]] || fail "cache appeared during build"
echo "Local cache $cache for $pin"
if [[ $pin == d2b5618* ]]; then
    echo "Review separately before pinning PREVIEW1_SHA256=$digest"
fi
