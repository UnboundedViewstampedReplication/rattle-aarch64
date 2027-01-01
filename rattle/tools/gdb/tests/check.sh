#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh PROGRAM [UNWINDER]: PROGRAM is stack.rt built at O3. Stops in `leaf` and asks for every caller.
set -euo pipefail

unwinder=${2:-$(dirname "$0")/../unwind.py}
found=$(gdb -batch -nx -x "$unwinder" -ex 'break stack::leaf' -ex run -ex backtrace "$1" 2>/dev/null |
  sed -En 's/^#[0-9]+ .* in (stack::)?([a-z_]+) \(\)$/\2/p' | head -n 4 | paste -sd ' ' -)
if [ "$found" != "leaf middle outer main" ]; then
  echo "backtrace: $found, not leaf middle outer main" >&2
  exit 1
fi
