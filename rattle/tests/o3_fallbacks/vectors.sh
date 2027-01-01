#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Builds vectors.rt at O3. It fails if one of its functions is left to the baseline generator, or if
# the program computes something else than it should.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/src/lib.rt")
source=$(realpath -s "$(dirname "$0")/vectors.rt")
mkdir -p "$1"
cd "$1"

"$rattle" build --unproved -O3 --library-crates core --crate-name vectors --output vectors \
    core="$core" vectors="$source",core 2> notes || { cat notes; exit 1; }

# The library's own fallbacks have no note here, and `main` may have any.
left=$(grep -E '`vectors::[a-z_]+` is left to the baseline generator' notes | grep -v '`vectors::main`' || true)
[ -z "$left" ] || { echo "left to the baseline generator:"; echo "$left"; exit 1; }

status=0
./vectors || status=$?
[ "$status" = 0 ] || { echo "vectors: wrong result, status $status"; exit 1; }
