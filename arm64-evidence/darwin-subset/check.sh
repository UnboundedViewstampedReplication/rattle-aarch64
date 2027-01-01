#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh: checks the map, the proofs from an empty cache, the samples and the backend's encoders, then that altered
# models are refused. ANTT names a built antt. It fetches the Darwin model from GitHub if it is not there.
# It writes only to rattle/build, which git ignores, and to copies beside this folder that it removes.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built antt executable}")
peer=$here/../../rattle/build/peers/wcygan
export LC_ALL=C
if [ ! -d "$here/../../rattle/build/mounts-proofs/a64_assembler" ]; then
    (cd "$here/../../rattle" && MOUNTS_EXTRA=modules-proofs MOUNTS_OUT=build/mounts-proofs bash bootstrap/mounts/generate.sh)
fi
bash "$here/fetch.sh"
cd "$here"
"$antt" --version
echo "Darwin model: wcygan/rattle $(cat "$peer/COMMIT")"
sha256sum "$peer"/arm64-model/antt/Arm64/{*,Proofs/Roundtrip}.antt src/*.antt | sed "s|$peer/||"
echo "== The map"
python3 -I -B subset.py "$peer"
echo "== The proofs, from an empty cache"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
log=$work/log
export ANTT_CACHE_DIR=$work/cache
"$antt" check src >"$log" 2>&1 || { cat "$log"; exit 1; }
sed -E 's/, in [0-9.]+ s$//' "$log"
if grep -E 'ON TRUST|^axiom |warning' "$log" >/dev/null; then echo "something was not checked"; exit 1; fi
echo "== The samples of the processor"
python3 -I -B samples.py "$antt"
echo "== The encoders of the Darwin backend"
python3 -I -B backend.py "$antt" "$peer"
echo "== Altered"
python3 -I -B controls.py "$antt" "$peer"
