#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# seeded.sh: a compiler from the Mac's saved MIR, compared with the native one that build.sh left.
# It needs SEED_PIN, and the Mac's files as macos/mir-inventory/seed.tar.xz.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
archive=$root/macos/mir-inventory/seed.tar.xz
[[ -f $archive ]] || { echo "the Mac's saved MIR isn't in this checkout: macos/mir-inventory/seed.tar.xz"; exit 1; }
work=$(mktemp -d "$RUNNER_TEMP/seed.XXXXXX")
tar -xf "$archive" -C "$work"
python3 -B "$root/macos/mir-inventory/seed.py" build "$work/mac" --pin "$SEED_PIN" \
  --compiler "$RUNNER_TEMP/compiler/stage2" --native "$RUNNER_TEMP/compiler" --out "$work/seeded"
