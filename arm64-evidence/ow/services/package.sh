#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Link the native C reference and Rattle routines into a static dual-mode program.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
native="$here/../../../rattle/compiler/backend/aarch64/runtime/tests/native/c"
cd "${1:?pass the generator build directory}"
if [ ! -e out/linux/all.s ]; then ./gen; fi
python3 -IB "$here/coverage.py" --header > services.h
# Branch from a second copy of the wrappers to a register snapshot instead of
# executing svc. Every instruction up to svc, including branch offsets, keeps
# its original size. The real invocation always uses the untouched first copy.
sed -E 's/rt_/probe_/g; s/\.inst 0xd4[01][[:xdigit:]]{4}1$/b snapshot/' out/linux/all.s > probe.s
cat >>probe.s <<'END'
    .text
    .balign 4
snapshot:
    adrp x9, captured
    add x9, x9, :lo12:captured
    stp x0, x1, [x9]
    stp x2, x3, [x9, #16]
    stp x4, x5, [x9, #32]
    str x8, [x9, #48]
    mov x9, #0
    ret
END
mkdir -p guest
gcc -Wall -Wextra -Werror -O2 -I. -static -Wl,-z,max-page-size=65536 \
  "$here/compare.c" "$native/tramp.s" "$native/defs_a.s" out/linux/all.s probe.s -o guest/check
cp "$here/run.sh" guest/
