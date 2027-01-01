#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# On AArch64 Linux. `run.sh words OUT` needs RATTLE and OW_CRATES, as ../oracle/encode.sh.
# `run.sh antt OUT` needs ANTT, MOUNTS (see README.md) and the rows of `cases.py mac` in OUT.
set -euo pipefail
export LC_ALL=C
[[ $(uname -s)-$(uname -m) == Linux-aarch64 && $# == 2 ]] || { echo "usage, on AArch64 Linux: $0 words|antt OUT" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
rattle=$(cd "$here/../../../rattle" && pwd)
backend=$rattle/compiler/backend/aarch64
mkdir -p "$2/mutants"
out=$(cd "$2" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cases() { python3 -B "$here/cases.py" "$@"; }
# mutate NAME FILE: replaces in FILE the text that the mutation names, which has to be there once.
mutate() {
    python3 -B - "$here" "$1" "$2" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import cases
spec = {**cases.ENCODER, **cases.MODEL}[sys.argv[2]]
old, new = spec[-3], spec[-2]
path = Path(sys.argv[3])
text = path.read_text()
if text.count(old) != 1:
    sys.exit(f"{sys.argv[2]}: {text.count(old)} places to change in {path}")
path.write_text(text.replace(old, new))
PY
}
names() { python3 -B -c "import sys; sys.path.insert(0, sys.argv[1]); import cases; print(*cases.$1)" "$here"; }

if [[ $1 == words ]]; then
    compiler=${RATTLE:?set RATTLE to a staged compiler}
    cache=${OW_CRATES:?set OW_CRATES to the native harness crates directory}
    std=(core os access global alloc heap std)
    prebuilt=("${std[@]}" base limits object)
    source <(sed -n '/^crate() {/,/^}/p' "$backend/runtime/tests/native/run.sh")
    cases probe > "$work/encode.rt"
    words() { # words SOURCE_DIR OUTPUT
        rm -rf "$work/crates"
        mkdir "$work/crates"
        for name in "${prebuilt[@]}"; do cp "$cache/$name".{interface,codegen-interface,object} "$work/crates/"; done
        crate a64_assembler "$1/lib.rt" "${std[@]}" object limits >&2
        crate probe "$work/encode.rt" "${std[@]}" a64_assembler object >&2
        objects=()
        for name in "${prebuilt[@]}" a64_assembler probe; do objects+=("$work/crates/$name.object"); done
        "$compiler" link --unproved --library-crates core,os,access,heap,global,alloc,std \
            --crate-name probe --output "$work/probe" "${objects[@]}" >&2
        "$work/probe" > "$2"
    }
    words "$backend/assembler/src" "$out/words.txt"
    for mutant in $(names ENCODER); do
        rm -rf "$work/source"
        cp -RL "$backend/assembler/src" "$work/source"
        chmod -R u+w "$work/source"
        mutate "$mutant" "$work/source/encode.rt"
        words "$work/source" "$out/mutants/$mutant.txt"
        echo "words with $mutant"
    done
elif [[ $1 == antt ]]; then
    antt=$(realpath "${ANTT:?set ANTT to a built Linux antt executable}")
    mounts=$(realpath "${MOUNTS:?set MOUNTS to the proof mounts}")
    export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$work/cache}
    project() { # project FILE NAME MODEL_DIR: writes an AnTT project with these mounts
        python3 -I - "$rattle" "$mounts" "$2" "$3" > "$1" <<'PY'
import json, sys
rattle, mounts, name, model = sys.argv[1:]
mounted = {"Rattle.a64_assembler": mounts + "/a64_assembler",
           "RattleIeee": rattle + "/logic/semantics/ieee", "RattleIntegers": rattle + "/logic/semantics/integers",
           "native": rattle + "/../antt/lib/native", "std": rattle + "/../antt/lib"}
if model:
    mounted["A64"] = model
print(json.dumps({"name": name, "native-extensions": ["nat", "char", "string"], "mounts": mounted}))
PY
    }
    check() { # check CHANGE RECEIPT: the module against a copy of the model, with one change if named
        rm -rf "$work/project" "$work/model"
        mkdir -p "$work/project/src"
        cp -RL "$backend/model/a64" "$work/model"
        chmod -R u+w "$work/model"
        if [[ -n $1 ]]; then
            file=$(python3 -B -c "import sys; sys.path.insert(0, sys.argv[1]); import cases; print(cases.MODEL[sys.argv[2]][0])" "$here" "$1")
            mutate "$1" "$work/model/src/$file"
        fi
        project "$work/model/antt-project.json" A64 ""
        project "$work/project/antt-project.json" WC13 "$work/model"
        echo 'pub mod Cases' > "$work/project/src/Lib.antt"
        cases antt "$out/before.txt" "$out/after.txt" > "$work/project/src/Cases.antt"
        status=0
        (cd "$work/project" && "$antt" check -j "${JOBS:-2}" --step-limit 400000000000 --memory-limit 9GiB src/Cases.antt) \
            > "$work/said" 2>&1 || status=$?
        # The receipt keeps the checker, the rejected names and the count, and no paths.
        { "$antt" --version
          sed -nE 's/^(src\/Cases\.antt:[0-9]+:[0-9]+: [A-Za-z]+: in `[a-z0-9_]+`).*/\1/p' "$work/said"
          grep -E '^src/Cases\.antt: [0-9]+ declaration' "$work/said" | cut -d';' -f1
        } > "$2" || { cat "$work/said" >&2; exit 1; }
        tail -1 "$2"
    }
    check "" "$out/antt.txt"
    for mutant in $(names MODEL); do
        check "$mutant" "$out/mutants/$mutant.txt"
    done
else
    echo "usage: $0 words|antt OUT" >&2
    exit 2
fi
