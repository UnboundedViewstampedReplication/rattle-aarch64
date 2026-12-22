#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# generate.sh: writes the crate of the table runtime's AArch64 listings, the twin of the one that
# `generate_sources` in bootstrap/steps.sh writes for x86-64. It needs antt on the PATH, and takes no
# arguments. Run it from anywhere; it writes under rattle/build.

set -euo pipefail
cd "$(dirname "$0")/../../../.."

crate=build/compiler/backend/aarch64/tables/listings
mkdir -p "$crate/src"
{
  cat compiler/backend/aarch64/tables/listings/line.rt
  antt nf --whole --no-cache compiler/backend/aarch64/tables/assembly/src/Print.antt text | tr -d '"'
} > "$crate/src/lib.rt"

# routine.rt names GROUP_0 to GROUP_7, each of GROUP_SIZE listings.
count=$(sed -En 's/.*pub const COUNT: u8 = ([0-9]+);.*/\1/p' "$crate/src/lib.rt")
size=$(sed -En 's/.*pub const GROUP_SIZE: u8 = ([0-9]+);.*/\1/p' "$crate/src/lib.rt")
if [ -z "$count" ] || [ -z "$size" ] || [ "$count" -gt $((size * 8)) ]; then
  echo "error: $crate/src/lib.rt holds $count listings, and routine.rt reads 8 groups of $size" >&2
  exit 1
fi
