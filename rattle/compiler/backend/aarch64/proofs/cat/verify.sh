#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# verify.sh write FILE           writes cat's executable into FILE, through `baseline_driver`.
# verify.sh run FILE [ARGS...]   computes it again and runs FILE only if FILE is those bytes, as a whole.
#
# Both build the driver and cat's MIR from this tree, and go on only if the MIR is the file that the tie was checked
# on: another one is refused with status 4. A FILE that differs is not run, with status 3. The pin is changed by hand,
# after a new tie has been checked, never by a script.
#
# The run of the driver is not proved. The tie (`specs/Tie.antt`) speaks of the pinned file of MIR.
set -euo pipefail
pin=01df5fef52203bfc584253f883d3010d3411e79cba70e8f99f9bfc0e50fd39ba
mode=${1:?usage: verify.sh write|run FILE}
file=${2:?usage: verify.sh write|run FILE}
shift 2
case $mode in write | run) ;; *) echo "verify: write or run" >&2; exit 2 ;; esac
file=$(cd "$(dirname "$file")" && pwd)/$(basename "$file")
here=$(cd "$(dirname "$0")" && pwd)
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
driver=//compiler/backend/aarch64/baseline_driver/run:run
(
  cd "$here/../../../../.."
  bazel build --norun_validations --remote_download_outputs=all "$driver" //tests/programs/cat:cat.baseline
  cp -L "$(bazel cquery --output=files "$driver")" "$d/driver"
  bazel aquery --output=jsonproto //tests/programs/cat:cat.baseline > "$d/aquery.json"
  command=$(python3 -I "$here/mir.py" "$d/aquery.json" "$d/cat.mir")
  cd "$(bazel info execution_root)"
  eval "$command"
) >&2
have=$(sha256sum < "$d/cat.mir" | cut -c1-64)
[ "$have" = "$pin" ] || { echo "verify: cat's MIR is $have, not the pinned $pin; nothing run" >&2; exit 4; }
"$d/driver" < "$d/cat.mir" > "$d/computed"
[ -s "$d/computed" ] || { echo "verify: the driver wrote nothing" >&2; exit 1; }
if [ "$mode" = write ]; then
  cp "$d/computed" "$file"
  chmod +x "$file"
  exit 0
fi
# What is compared and run is one private copy.
cp -- "$file" "$d/file"
cmp -s "$d/computed" "$d/file" || { echo "verify: $file is not the computed bytes; not run" >&2; exit 3; }
chmod +x "$d/file"
status=0
"$d/file" "$@" || status=$?
exit $status
