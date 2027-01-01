#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# From the disposable Linux rattle/ view prepared by view.sh.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$here/finite-process.sh" --prepare "$work/run"
cd "$work/run"
for name in UserTurn KernelTurn Execution; do
    cp "$here/$name.antt" bootstrap/proof/src/
    echo "pub mod $name" >> bootstrap/proof/src/Lib.antt
done
sha256sum "$antt" bootstrap/proof/src/{Execution,FiniteProcess,KernelTurn,UserTurn,OWTyped}.antt
cd bootstrap/proof
"$antt" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB src/Execution.antt
