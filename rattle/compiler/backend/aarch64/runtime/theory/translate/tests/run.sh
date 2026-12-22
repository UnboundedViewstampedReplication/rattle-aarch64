#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh: the routines of the twin and the spec of this library, on the same data. `collect.c` makes
# the calls of `fstat`, `semctl`, `epoll_wait` and `getdents` through Linux and through the routines,
# on this kernel, and writes what both gave. The spec is run on what Linux gave, with `antt nf`, and
# has to make what the routine made. It needs AArch64 Linux, antt (on the path, or ANTT), python3, cc (or CC)
# and a `rattle` compiler (RATTLE, as `runtime/tests/native/run.sh` takes it, which this runs to get the
# routines). The work goes in $WORK, by default a new directory. SKIP_MOUNTS=1 keeps the mounts of build/.
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
rattle=$(cd "$here/../../../../../../.." && pwd)
work=${WORK:-$(mktemp -d)}
export WORK=$work
mkdir -p "$work/check/src"
[ -n "${SKIP_MOUNTS:-}" ] || MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs "$rattle/bootstrap/mounts/generate.sh" > /dev/null
WORK=$work/native "$here/../../../tests/native/run.sh" > "$work/native.log"
(cd "$work/native/stage" && ${CC:-cc} -O1 -march=armv8.1-a -o "$work/collect" "$here/collect.c" tramp.s defs_a.s linux/all.s 2> "$work/cc.log")
"$work/collect" > "$work/collected.txt"
python3 -B "$here/gen_check.py" "$work/collected.txt" "$work/check/src/Check.antt"
printf '%s\n' '-- The check.' '' 'pub mod Check' > "$work/check/src/Lib.antt"
cat > "$work/check/antt-project.json" <<JSON
{
  "name": "SpecCheck",
  "mounts": {
    "A64Translate": "$rattle/compiler/backend/aarch64/runtime/theory/translate",
    "A64": "$rattle/compiler/backend/aarch64/model/a64",
    "native": "$rattle/antt/lib/native",
    "std": "$rattle/antt/lib"
  },
  "native-extensions": ["nat"]
}
JSON
python3 -B "$here/compare.py" "$work/collected.txt"
