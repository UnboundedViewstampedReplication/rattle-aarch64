#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# cost.sh SOURCE SEED NEW_DIRECTORY: the clean build of SOURCE and then the build seeded from the Mac's saved
# MIR in SEED, one after the other on this machine, each under measure.py. It needs SEED_PIN. CPUS, such as
# 0-3, holds both to those processors.
set -euo pipefail
[[ $# == 3 ]] || { echo 'usage: cost.sh SOURCE SEED NEW_DIRECTORY' >&2; exit 2; }
ci=$(cd "$(dirname "$0")" && pwd)
source=$(cd "$1" && pwd)
seed=$(cd "$2" && pwd)
mkdir "$3"
work=$(cd "$3" && pwd)
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-2}
held=()
[[ -z ${CPUS:-} ]] || held=(taskset -c "$CPUS")
cd "$work"
${held[@]+"${held[@]}"} python3 -B "$ci/measure.py" "$work/clean.json" bash "$ci/build.sh" "$source" "$work/compiler"
# seeded.sh takes the clean build's compiler, to compare with, from $RUNNER_TEMP/compiler.
RUNNER_TEMP=$work ${held[@]+"${held[@]}"} python3 -B "$ci/measure.py" "$work/seeded.json" bash "$ci/seeded.sh" "$seed"
