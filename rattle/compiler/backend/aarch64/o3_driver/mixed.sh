#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# mixed.sh: builds `example` through `o3_driver/run`, which offers each function to O3 and leaves what O3 declines to the
# baseline generator. Prints what was declined, the SHA-256 of the MIR file and of the executable, runs it, and then
# gives the driver a cut MIR file. Run it on arm64 Linux. See ../proofs/MIXED_BUILD.md.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
flags="--define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on"
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
driver=//compiler/backend/aarch64/o3_driver/run:run
program=//compiler/backend/aarch64/o3_driver/example:example
(
  cd "$here/../../../.."
  bazel build $flags --norun_validations --remote_download_outputs=all "$driver" "$program"
  cp -L "$(bazel cquery $flags --output=files "$driver")" "$d/driver"
  bazel aquery $flags --output=jsonproto "$program" > "$d/aquery.json"
  command=$(python3 -I "$here/../proofs/cat/mir.py" "$d/aquery.json" "$d/example.mir")
  cd "$(bazel info $flags execution_root)"
  eval "$command"
) >&2
"$d/driver" < "$d/example.mir" > "$d/bin"
echo "MIR        $(sha256sum < "$d/example.mir" | cut -c1-64)"
echo "executable $(sha256sum < "$d/bin" | cut -c1-64)"
chmod +x "$d/bin"
status=0
"$d/bin" || status=$?
[ "$status" = 80 ] || { echo "FAIL the program's status: $status"; exit 1; }
echo "run        status $status, as the source says"
head -c 1000 "$d/example.mir" > "$d/cut.mir"
status=0
"$d/driver" < "$d/cut.mir" > "$d/none" || status=$?
[ "$status" = 1 ] && [ ! -s "$d/none" ] || { echo "FAIL the cut file: status $status"; exit 1; }
echo "cut file   status 1, nothing written"
