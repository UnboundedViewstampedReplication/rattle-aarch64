#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Negative controls for a known good Preview 3 pair. Never load a damaged library.
set -euo pipefail
[[ $# == 2 ]] || { echo "usage: test-pair.sh UVR_REPO PAIR_DIR" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
uvr=$(realpath "$1")
pair=$(realpath "$2")
work=$(mktemp -d)
work=$(realpath "$work")
trap 'rm -rf "$work"' EXIT
cd "$work"
printf '#!/bin/sh\necho "unexpected test invocation" >&2\nexit 1\n' > python3
chmod +x python3
export PATH="$work:$PATH"
mkdir copy
cd copy
cp "$pair"/{libuvr.so,uvr_core_lib,UVR_COMMIT,RATTLE_COMMIT,COMPILER_SHA256,SHA256SUMS} .
chmod u+w libuvr.so UVR_COMMIT COMPILER_SHA256 SHA256SUMS
manifest() { sha256sum libuvr.so uvr_core_lib UVR_COMMIT RATTLE_COMMIT COMPILER_SHA256; }
manifest | cmp - SHA256SUMS
reject() {
    local result
    if result=$(bash "$here/replay.sh" --preview3 "$uvr" "$PWD" 2>&1) ||
        [[ $result != "replay.sh: $1" ]]; then
        echo "Expected rejection for $1, got $result" >&2
        exit 1
    fi
    echo "PASS: $1"
}

printf x >> libuvr.so
reject "pair checksum mismatch"
cp "$pair/libuvr.so" .
printf '%040d\n' 0 > UVR_COMMIT
manifest > SHA256SUMS
reject "pair belongs to another UVR commit"
cp "$pair/UVR_COMMIT" .
printf '%064d\n' 0 > COMPILER_SHA256
manifest > SHA256SUMS
reject "wrong compiler digest"
