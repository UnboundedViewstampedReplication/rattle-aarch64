#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh RUN VERIFIED CALLED.mir HELLO.mir UNUSED.mir
set -euo pipefail
run=$1 verified=$2 called=$3 hello=$4 unused=$5
d=$TEST_TMPDIR

"$verified" < "$unused" > "$d/unused"
chmod +x "$d/unused"
[ "$("$d/unused")" = hello ] || { echo "FAIL: unused didn't print hello"; exit 1; }

if "$verified" < "$called" > "$d/called" 2> "$d/called.err"; then
  echo "FAIL: called was built"; exit 1
fi
grep -q 'the theorem leaves out the system call `getpgrp`' "$d/called.err" \
  || { echo "FAIL: another refusal:"; cat "$d/called.err"; exit 1; }

# `run` builds the crates as they are.
"$run" < "$hello" > "$d/hello.run"
"$verified" < "$hello" > "$d/hello"
cmp "$d/hello.run" "$d/hello" || { echo "FAIL: hello's bytes differ"; exit 1; }
echo "PASS: $(cat "$d/called.err")"
