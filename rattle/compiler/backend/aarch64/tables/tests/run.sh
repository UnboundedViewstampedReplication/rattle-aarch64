#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh: assembles the AArch64 table listings and runs them. It needs an AArch64 Linux machine with
# antt, python3, gcc and GNU as (version 2.35 or later, for armv8.1-a), and writes only to a temporary
# folder and to rattle/build, where `generate.sh` puts the listings.
#
# It makes two programs from tests/harness.c. One runs the stubs of src/stubs.rt and the listings that
# `generate.sh` writes, the other the procedures of tests/antt, which use every form of the runtime's
# language and are compiled like the runtime's own.

set -euo pipefail
cd "$(dirname "$0")/../../../../.."
tests=compiler/backend/aarch64/tables/tests
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

compiler/backend/aarch64/tables/generate.sh
real=build/compiler/backend/aarch64/tables/listings/src/lib.rt
antt nf --whole --no-cache $tests/antt/src/Tests.antt text | tr -d '"' > "$work/synthetic.rs"

python3 -I $tests/to_gas.py "$real" compiler/backend/aarch64/tables/src/stubs.rt \
  compiler/backend/abi/tables/recipes/src/format.rt > "$work/real.s"
python3 -I $tests/to_gas.py "$work/synthetic.rs" > "$work/synthetic.s"

# A listing keeps the registers that AAPCS64 has a callee keep, and the thread's register x18.
for assembly in real synthetic; do
  if grep -En '\b[xw](8|1[89]|2[0-9])\b' "$work/$assembly.s"; then
    echo "error: $assembly.s uses a register that a listing may not" >&2
    exit 1
  fi
done

for program in real synthetic; do
  upper=$(echo $program | tr a-z A-Z)
  gcc -O1 -no-pie -D"$upper" -o "$work/$program" $tests/harness.c "$work/$program.s"
  echo "== $program"
  "$work/$program"
done
