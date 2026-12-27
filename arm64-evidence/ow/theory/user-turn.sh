#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from a disposable rattle/ prepared by view.sh. Imports use the existing cache.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$here/finite-process.sh" --prepare "$work/project"
cd "$work/project"
cp "$here/UserTurn.antt" bootstrap/proof/src/
echo 'pub mod UserTurn' >> bootstrap/proof/src/Lib.antt
sha256sum "$antt" bootstrap/proof/src/{UserTurn,FiniteProcess}.antt
cd bootstrap/proof
"$antt" --version
"$antt" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB src/UserTurn.antt
