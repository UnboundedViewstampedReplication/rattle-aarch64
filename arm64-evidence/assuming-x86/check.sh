#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# check.sh SOURCE COMPILER REPORT
#
# Runs the `assuming` program and its variants of the checkout SOURCE with COMPILER, which build.sh wrote,
# and writes what each one did to the new file REPORT. It fails if any of them did otherwise than it has to.
set -euo pipefail

[[ $# == 3 ]] || { echo 'usage: check.sh SOURCE COMPILER REPORT' >&2; exit 2; }
compiler=$(realpath -e "$2") report=$(realpath -m "$3")
[[ ! -e $report ]] || { echo "output exists: $report" >&2; exit 2; }
cd "$1/rattle"
revision=$(git rev-parse HEAD)
install -D "$compiler" build/rattle

{
  echo "revision $revision"
  echo "machine $(uname -sm)"
  echo "compiler stage 3 (dev build of the whole compiler), sha256 $(sha256sum build/rattle | cut -d' ' -f1)"
} > "$report"

status=0
# The program as written: its verdict with axioms, and a run that has to end with status 42.
# Bazel records each test's own outcome in its build events.
events=$(mktemp)
bazel test //tests/programs/assuming:all --build_event_json_file="$events" || status=1
python3 -I - "$events" >> "$report" << 'END' || status=1
import json, sys

results = {}
for line in open(sys.argv[1]):
    event = json.loads(line)
    if "testSummary" in event.get("id", {}):
        results[event["id"]["testSummary"]["label"]] = event["testSummary"]["overallStatus"]
for label, status in sorted(results.items()):
    print(f"program {label} {status}")
sys.exit(not results or set(results.values()) != {"PASSED"})
END

# The variants: each says whether it proves, or fails for its own reason.
bazel test //tests/programs:variants_test --test_env=VARIANTS=assuming || status=1
log=bazel-testlogs/tests/programs/variants_test/test.log
grep -E '^assuming (proves|fails):' "$log" >> "$report" || status=1

# Every case that the script lists has to be in the report.
for kind in proves fails; do
  wanted=$(grep -cE "^ +$kind assuming " tests/programs/assuming/variants.sh)
  found=$(grep -cE "^assuming $kind:" "$report" || true)
  echo "$kind: $found of $wanted" >> "$report"
  [[ $found == "$wanted" ]] || status=1
done
cat "$report"
exit $status
