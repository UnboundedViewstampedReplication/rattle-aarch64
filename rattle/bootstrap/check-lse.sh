#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check-lse.sh [CPUINFO]: fails if CPUINFO, by default /proc/cpuinfo, shows a processor without the atomics of
# ARMv8.1 (LSE), which the AArch64 code of the compiler uses. A file that can't be read or lists no features passes.

set -euo pipefail

cpuinfo=${1:-/proc/cpuinfo}
[ -r "$cpuinfo" ] || exit 0
awk '/^Features/ && !/[ \t]atomics([ \t]|$)/ { exit 1 }' "$cpuinfo" || {
  echo "error: this processor lacks ARMv8.1 atomics (LSE), which the AArch64 compiler and its programs need" >&2
  exit 1
}
