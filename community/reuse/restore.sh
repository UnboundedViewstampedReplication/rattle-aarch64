#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Restore only a local compiler and its notices into a fresh, pinned checkout.
set -euo pipefail

fail() { echo "restore.sh: $*" >&2; exit 1; }
if [[ $# == 4 && $1 == --preview1-sha256 ]]; then
    source_pin=d2b5618580957cf53fb0bb60079857e06c39df39
    digest=$2
    [[ $digest =~ ^[0-9a-f]{64}$ ]] || fail "expected a lowercase SHA-256 from a trusted Preview 1 build"
    shift 2
elif [[ $# == 2 ]]; then
    source_pin=5543430c9a63f867156b78238e620887442085f1
    digest=a091973a863e2bcfa501f8ce8255396d596642acefe4b2a058d99491007247bd
else
    fail "usage: restore.sh [--preview1-sha256 SHA256] CACHE_DIR FRESH_CHECKOUT"
fi
cache=$1
tree=$2

[[ -f "$cache/rattle" ]] || fail "missing cached compiler"
[[ -s "$cache/notices/README.md" ]] || fail "missing compiler notices"
[[ -e "$tree/.git" && -f "$tree/rattle/BUILD.bazel" ]] || fail "expected a Rattle checkout"
[[ $(git -C "$tree" rev-parse HEAD) == "$source_pin" ]] || fail "wrong compiler source revision"
changes=$(git -C "$tree" status --porcelain --ignored --untracked-files=all)
[[ -z $changes ]] || fail "use a fresh checkout before adding the application"
dest=$tree/rattle/build
[[ ! -e $dest && ! -L $dest ]] || fail "build directory already exists"

tmp=$(mktemp -d "$tree/rattle/.restore.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
install -m 755 "$cache/rattle" "$tmp/rattle"
actual=$(sha256sum < "$tmp/rattle")
[[ ${actual%% *} == "$digest" ]] || fail "compiler SHA-256 mismatch"
cp -R "$cache/notices" "$tmp/notices"
mv "$tmp" "$dest"
echo "$digest  $dest/rattle"
