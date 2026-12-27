#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Invoke from a disposable rattle/ prepared by view.sh. Check only KernelTurn.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$here/finite-process.sh" --prepare "$work/check"
cd "$work/check"
cp "$here/KernelTurn.antt" bootstrap/proof/src/
echo 'pub mod KernelTurn' >> bootstrap/proof/src/Lib.antt
sha256sum "$antt" bootstrap/proof/src/{KernelTurn,FiniteProcess}.antt
"$antt" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB bootstrap/proof/src/KernelTurn.antt
