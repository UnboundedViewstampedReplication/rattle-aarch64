#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# step.sh NAME COMMAND...
#
# Runs one check, keeps its output in $RUNNER_TEMP/logs/NAME.log and adds its outcome to the report.
set -uo pipefail
name=$1; shift
mkdir -p "$RUNNER_TEMP/logs"
"$@" 2>&1 | tee "$RUNNER_TEMP/logs/$name.log"
status=${PIPESTATUS[0]}
if [ "$status" = 0 ]; then outcome=PASS; else outcome="FAIL (exit $status)"; fi
echo "$outcome $name: $(tail -n 1 "$RUNNER_TEMP/logs/$name.log" | cut -c 1-300)" >> "$RUNNER_TEMP/report.txt"
exit "$status"
