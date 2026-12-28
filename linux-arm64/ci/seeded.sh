#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# seeded.sh SEED: a compiler from the Mac's saved MIR in SEED, as seed.py export wrote it, compared with the
# native one that build.sh left. It needs SEED_PIN.
set -euo pipefail
[[ $# == 1 ]] || { echo 'usage: seeded.sh SEED' >&2; exit 2; }
root=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d "$RUNNER_TEMP/seeded.XXXXXX")
python3 -B "$root/macos/mir-inventory/seed.py" build "$1" --pin "$SEED_PIN" \
  --compiler "$RUNNER_TEMP/compiler/stage2" --native "$RUNNER_TEMP/compiler" --out "$work/out"
