#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# From the disposable Linux rattle/ view prepared by view.sh.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd)
view=$(pwd -P)
antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bash "$here/finite-process.sh" --prepare "$work/run"
cd "$work/run"
ln -s "$view/compiler" compiler
bash "$here/allowed.sh"
proof=bootstrap/proof/src
for name in WordBridge Service Emitted Joined; do
    cp "$here/bridge/$name.antt" "$proof/"
    echo "pub mod $name" >> "$proof/Lib.antt"
done
for name in UserTurn KernelTurn Execution CallEvent RunEvents ArmProcess; do
    cp "$here/$name.antt" "$proof/"
    echo "pub mod $name" >> "$proof/Lib.antt"
done
sha256sum "$antt" "$proof"/{ArmProcess,RunEvents,CallEvent,Execution,FiniteProcess,KernelTurn,UserTurn,WordBridge,Service,Emitted,Joined,Allowed,ARMSuffices}.antt
cd bootstrap/proof
"$antt" check -j "${JOBS:-3}" --step-limit 400000000000 --memory-limit 11GiB src/ArmProcess.antt
