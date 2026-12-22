#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh: the hardware check of the lowering. See README.md.
#
#   run.sh [--count N] [--seed S] [--groups move,alu,...] [--chunk N]
#
# It needs AArch64 Linux, antt on the path (or ANTT), python3, gcc and the GNU binutils. It works in WORK and
# writes its results to OUT (by default a new directory, and `results/` in it). `--resume` wants the WORK of
# the run to resume. SKIP_MOUNTS=1 keeps the mounts that build/mounts already has.
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
rattle=$(cd "$here/../../../../../.." && pwd)
work=${WORK:-$(mktemp -d)}
out=${OUT:-$work/results}

[ -n "${SKIP_MOUNTS:-}" ] || MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs "$rattle/bootstrap/mounts/generate.sh"
case " $* " in
  *" --resume "*) ;;
  *) rm -rf "$work/proj" "$work/state.pkl" ;;
esac
mkdir -p "$work" "$out"
gcc -O2 -static -fno-stack-protector -Wall -Wextra -o "$work/record" "$here/../vectors/record.c"
RATTLE=$rattle RECORD=$work/record python3 -B "$here/virt.py" "$work" "$out" "$@"
echo "the results are in $out"
