#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run in UVR after compare.sh succeeds, before uploading the development pair.
set -euo pipefail
export GIT_NO_REPLACE_OBJECTS=1
[[ $# == 1 ]] || { echo "usage: notices.sh BUNDLE_DIR" >&2; exit 2; }
port=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
pin=$(cat "$1/pair/RATTLE_COMMIT")
[[ $pin == d2b5618580957cf53fb0bb60079857e06c39df39 || $pin == 5543430c9a63f867156b78238e620887442085f1 ]]
[[ $(git rev-parse HEAD) == "$(cat "$1/pair/UVR_COMMIT")" ]]
out=$1/notices
mkdir "$out"
git show HEAD:LICENSE > "$out/UVR-LICENSE"
docs=$(rustc --print sysroot)/share/doc/rust
cp -R "$docs/COPYRIGHT-library.html" "$docs/licenses" "$out/"
git -C "$port" archive "$pin" LICENSE NOTICE rattle/LICENSE rattle/NOTICE \
    ':(glob)rattle/library/**/LICENSE*' ':(glob)rattle/library/**/COPYRIGHT*' \
    ':(glob)rattle/library/**/AUTHORS' ':(glob)rattle/library/**/UNLICENSE' |
    tar -xf - -C "$out"
