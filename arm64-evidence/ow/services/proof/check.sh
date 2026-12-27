#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Keep the call table and all checker products outside the working copy.
set -euo pipefail
root=$(cd "$(dirname "$0")/../../../.." && pwd)
checker=$(realpath "$(command -v "${ANTT:-antt}")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir -p rattle arm64-evidence/ow/services
ln -s "$root/antt" antt
ln -s "$root/x86-model" x86-model
ln -s "$root/rattle/bazel" rattle/bazel
ln -s "$root/rattle/third_party" rattle/third_party
cp -R "$root/rattle/antt" "$root/rattle/logic" rattle/
cp -R "$root/arm64-evidence/ow/services/proof" arm64-evidence/ow/services/
(
  cd rattle
  source "$root/rattle/bootstrap/steps.sh"
  write_call_table build/call-table/src
)
cd arm64-evidence/ow/services/proof
"$checker" --version
"$checker" check --no-cache -j 4 src
