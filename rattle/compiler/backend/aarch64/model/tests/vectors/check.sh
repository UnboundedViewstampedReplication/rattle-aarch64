#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks the A64 model against the hardware vectors of `run.sh`.
#
#   check.sh [--classes integer,memory,...] [--forms Alu,Load,...] [--limit N] [--chunk N] [--no-diagnose]
#            [--vectors DIR] [--work DIR]
#
# Each vector becomes an AnTT lemma `run ... ≡ [what the processor did]`, proved by `refl`, and `antt check`
# runs them (`gen_lemmas.py` writes them, `b2.py` runs and reports; both say how). A lemma that only needs
# an `unfolding` line gets one. For each vector that fails, `antt nf` gives the model's numbers, so that the
# report says which register differs. The report goes to stdout and to report.txt in the work directory, and
# the failures to failures.tsv: id, class, form, owner, what differs.
#
# Without `--vectors` it records them first. It needs what run.sh needs, and antt (on the path, or ANTT). The
# work goes in $WORK, by default a new directory. SKIP_MOUNTS=1 keeps the mounts of build/. It exits 0 if every vector that the model can be compared on
# passed, 1 if some differ, 2 if the model itself does not check.
set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
work=${WORK:-$(mktemp -d)}
rattle=$(cd "$here/../../../../../.." && pwd)
# The model is mounted over build/mounts-proofs. SKIP_MOUNTS=1 keeps the ones that are there.
[ -n "${SKIP_MOUNTS:-}" ] || MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs "$rattle/bootstrap/mounts/generate.sh" > /dev/null
args=("$@")
case " $* " in
  *" --vectors "*) ;;
  *)
    WORK=$work/record OUT=$work/vectors "$here/run.sh" --no-sample > "$work/record.log"
    args+=(--vectors "$work/vectors") ;;
esac
case " $* " in *" --work "*) ;; *) args+=(--work "$work/check") ;; esac
exec python3 -u "$here/b2.py" "${args[@]}"
