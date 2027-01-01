#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# In Lima, replay the pair produced by the UVR comparison workflow.
set -euo pipefail
export GIT_NO_REPLACE_OBJECTS=1

fail() { echo "download.sh: $*" >&2; exit 1; }
args=()
if [[ ${1:-} == --preview3 ]]; then
    args+=(--preview3)
    shift
fi
[[ $# == 2 && $2 =~ ^[1-9][0-9]*$ ]] || fail "usage: download.sh [--preview3] UVR_REPO RUN_ID"
if [[ ${#args[@]} == 0 && ! ${PREVIEW1_SHA256:-} =~ ^[0-9a-f]{64}$ ]]; then
    fail "set PREVIEW1_SHA256 from the trusted compiler build"
fi
repo=UnboundedViewstampedReplication/uvr-core
rev=$(git -C "$1" rev-parse --verify HEAD)
[[ $rev =~ ^[0-9a-f]{40}$ ]] || fail "expected a UVR commit"

# A successful run from a fork or a different workflow is not a trusted build.
gh api --hostname github.com "repos/$repo/actions/runs/$2" |
    python3 -Ic '
import json, sys
repo, rev, run_id = sys.argv[1:]
run = json.load(sys.stdin)
if not (run["id"] == int(run_id) and run["status"] == "completed"
        and run["conclusion"] == "success" and run["head_sha"] == rev
        and run["repository"]["full_name"] == run["head_repository"]["full_name"] == repo
        and run["path"] == ".github/workflows/uvr-arm64.yml"
        and run["head_branch"] == "rattle" and run["event"] in ("push", "workflow_dispatch")):
    sys.exit("download.sh: expected a successful UVR ARM64 run on rattle at " + rev)
' "$repo" "$rev" "$2"

bundle=$(mktemp -d)
trap 'rm -rf "$bundle"' EXIT
gh run download "$2" --repo "github.com/$repo" --name "uvr-arm64-$rev" --dir "$bundle"
# replay.sh checks the embedded commit and compiler digest before loading either library.
bash "$(dirname "$0")/replay.sh" "${args[@]}" "$1" "$bundle/pair"
