#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# check.sh OUT: checks with `antt check` the modules about cat, which no Bazel test reaches, over the MIR that
# this checkout compiles cat to. Fails if a module is refused or has a hole. Linux with GNU tools. The
# checkout is copied; nothing in it is written. ANTT and BAZEL as in run.sh.
set -euo pipefail
[ $# = 1 ] || { sed -n 5,8p "$0"; exit 2; }
mkdir -p "$1"
out=$(realpath "$1") here=$(dirname "$(realpath "$0")")
bash "$here/tree.sh"
tree=$(realpath "$here/../../..")
bazel=${BAZEL:-bazel}
cd "$tree"
"$bazel" build --norun_validations --remote_download_outputs=all @antt_src//:antt @a64_linux_model//:all \
  //tests/programs/cat:cat.baseline
base=$("$bazel" info output_base)
export ANTT=${ANTT:-$(realpath "$tree/bazel-bin/external/+antt_src+antt_src/antt")}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$out/antt-cache} LC_ALL=C

# cat's MIR, as the build of this tree compiles it, is the file that CatBytes spells out.
"$bazel" aquery --output=jsonproto //tests/programs/cat:cat.baseline > "$out/aquery.json"
command=$(python3 -I "$tree/compiler/backend/aarch64/proofs/cat/mir.py" "$out/aquery.json" "$out/cat.mir")
(cd "$("$bazel" info execution_root)" && eval "$command")
python3 -I "$here/mirbytes.py" "$out/cat.mir" --check

work=$(mktemp -d "$out/check.XXXXXX")
bash "$here/tree.sh" "$work"
cd "$work/rattle"
python3 -I "$here/compose.py" . "$base/external/+a64_linux_model+a64_linux_model" > "$out/compose.log"
for d in backend proof mounts; do
  [ ! -d bootstrap/aarch64/$d ] || (cd bootstrap/aarch64/$d && find . -type f -name '*.antt' -exec cp --parents {} ../../$d/ \;)
done
python3 -I "$here/names.py"
python3 -I "$here/flat.py" > "$out/view.log"
MOUNTS_EXTRA=modules-a64 bash bootstrap/mounts/generate.sh > "$out/mounts.log" 2>&1 || { tail -30 "$out/mounts.log"; exit 7; }
python3 -I "$here/listing.py" >> "$out/view.log"
python3 -I "$here/onelib.py" >> "$out/view.log"

failed=0
# The modules that have to check, and those that `goals` lists, which are checked when they are there.
modules="Theorem Cat CatBytes CatTie CatWhole InstanceSource CatInstance CatGoals FramesValid Index Mounted"
for module in $(sed 's/#.*//' "$here/goals"); do
  if [ -f "bootstrap/proof/src/$module.antt" ]; then modules="$modules $module"; else echo "not there: goal $module"; fi
done
for module in $modules; do
  log=$out/$module.log
  if "$ANTT" check --step-limit 400000000000 --memory-limit "${ANTT_MEMORY:-8GiB}" -j "${JOBS:-4}" \
    "bootstrap/proof/src/$module.antt" > "$log" 2>&1 && ! grep -qE '[1-9][0-9]* (rejected|with holes)' "$log"; then
    echo "checked: $module: $(grep -oE '[0-9]+ declaration\(s\) admitted, [0-9]+ rejected, [0-9]+ with holes' "$log" | tail -1)"
  else
    echo "FAILED: $module (log: $log)"; grep -m5 error "$log" || tail -5 "$log"; failed=1
  fi
done
exit $failed
