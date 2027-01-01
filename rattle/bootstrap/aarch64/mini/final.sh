#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# final.sh OUT RUN [PROGRAM]: has antt-core accept, for the file RUN/cat that run.sh computed (RUN is run.sh's OUT), the term
# that it meets cat's claim, and refuse it with one bit of the file changed, with another main, and for the backend
# given the program without its first static. Linux with GNU tools. The checkout is copied; nothing in it is written.
# KERNEL is new (default) or proved, the second mode; JOBS, MEMORY and ANTT_MEMORY bound the checkers; BAZEL, ANTT and PROGRAM as in run.sh, with the
# same PROGRAM as made RUN.
set -euo pipefail
[ $# = 2 ] || [ $# = 3 ] || { sed -n 5,9p "$0"; exit 2; }
program=${3:-cat}
mkdir -p "$1"
out=$(realpath "$1") run=$(realpath "$2") here=$(dirname "$(realpath "$0")")
tree=$(realpath "$here/../../..")
bazel=${BAZEL:-bazel}
bash "$here/tree.sh"
for f in "$run/cat" "$run/work.tgz"; do [ -s "$f" ] || { echo "no $f: run run.sh first" >&2; exit 2; }; done
cd "$tree"
python3 -I "$here/packages.py" --check

# The program's verdict, then the compiler's logic for arm64: their caches hold the theorem that the term applies.
keep() {
  local bin=$(cd "$("$bazel" info bazel-bin)" && pwd -P)
  (cd "$bin" && find . -maxdepth 8 -type d \( -name '*.contracts.cache' -o -name '*.theorem.cache' -o -name '*.verdict.cache' -o -name '*_logic' \) | sed 's|^\./||') |
    while read -r c; do mkdir -p "$out/$1/$(dirname "$c")"; cp -rL --no-preserve=mode "$bin/$c" "$out/$1/$c"; done
}
rm -rf "${out:?}/cat" "${out:?}/drv"
"$bazel" test --remote_download_outputs=all --norun_validations "//tests/programs/$program:$program.baseline_test"
keep cat
"$bazel" build --remote_download_outputs=all --define=a64_logic=on //compiler:backend_logic //compiler:front_logic
keep drv
"$bazel" build @antt_src//:antt @antt_src//:antt-core @a64_linux_model//:all
base=$("$bazel" info output_base)
export ANTT=${ANTT:-$(realpath "$tree/bazel-bin/external/+antt_src+antt_src/antt")}
export ANTT_CACHE_DIR=$out/antt-cache LC_ALL=C
core=$out/antt-core
cp -f "$(realpath "$tree/bazel-bin/external/+antt_src+antt_src/antt-core")" "$core"

# The backend and its proof in the arm64 view, with the file's words and the run's hints as two more modules.
work=$(mktemp -d "$out/tree.XXXXXX")
bash "$here/tree.sh" "$work"
bash "$here/mirbytes.sh" "$program" "$work" "$out"
cd "$work/rattle"
python3 -I "$here/compose.py" . "$base/external/+a64_linux_model+a64_linux_model" > "$out/compose.log"
for d in backend proof mounts; do
  [ ! -d bootstrap/aarch64/$d ] || (cd bootstrap/aarch64/$d && find . -type f -name '*.antt' -exec cp --parents {} ../../$d/ \;)
done
python3 -I "$here/gen.py" "$run/cat" "$run/work.tgz" bootstrap/proof/src
python3 -I "$here/cathints.py" "$run/work.tgz" bootstrap/proof/src
# antt's cache holds what a checked file imports, not the file itself: the term's modules are checked through one that
# imports them.
printf 'from RattleMiniProof.%s use %s\n' F0Final Statement CatGoals Crates CatInstance ReadType > bootstrap/proof/src/FinalAll.antt
printf 'pub mod %s\n' CatHints F0Pieces F0Final FinalAll >> bootstrap/proof/src/Lib.antt
python3 -I "$here/names.py"
python3 -I "$here/flat.py" > "$out/view.log"
MOUNTS_EXTRA=modules-a64 bash bootstrap/mounts/generate.sh > "$out/mounts.log" 2>&1 || { tail -30 "$out/mounts.log"; exit 7; }
python3 -I "$here/listing.py" >> "$out/view.log"
python3 -I "$here/onelib.py" >> "$out/view.log"
"$ANTT" check --step-limit 400000000000 --memory-limit "${ANTT_MEMORY:-8GiB}" -j "${JOBS:-8}" \
  bootstrap/proof/src/FinalAll.antt > "$out/FinalAll.log" 2>&1 || { grep -m5 error "$out/FinalAll.log" || tail -20 "$out/FinalAll.log"; exit 5; }
grep -qE '[1-9][0-9]* (rejected|with holes)' "$out/FinalAll.log" && { tail -5 "$out/FinalAll.log"; exit 5; }
echo "checked: F0Final, CatGoals, CatInstance"

# judge CASE STATUS OUTPUT: the term must be accepted, and it and the verdict's theorem rest on no axiom; each
# changed term must be refused by the kernel as ill-typed, not for any other reason.
judge() {
  if [ "$1" = final ]; then
    [ "$2" = 0 ] || { echo "FAILED: $1: not accepted (exit $2)"; return 1; }
    local name line
    for name in F0.final Program.theorem; do
      line=$(grep -A2 -E "^(sealed )?\"${name//./\\.}\"( \\{[^}]*\\})? :" "$3" | grep "rests on" || true)
      echo "$name: ${line:0:200}"
      [[ $line == *"; axioms: none" ]] || { echo "FAILED: $name does not rest on no axiom"; return 1; }
    done
  else
    [ "$2" = 1 ] && grep -qE "^antt-core: \"$1\.core\.antt\": \"F0\.final\": [0-9:]+ TypeMismatch:" "$3" ||
      { echo "FAILED: $1: not refused as ill-typed (exit $2)"; return 1; }
    echo "refused: $1"
  fi
}

kernel=${KERNEL:-new}
failed=0
for mode in record controls; do
  j=$out/term-$mode
  rm -rf "${j:?}"
  mkdir -p "$j/mini" "$j/out"
  # The checked files of the three modules and of all they import.
  python3 -I - "$ANTT_CACHE_DIR" "$j/mini" <<'P'
import os, shutil, sys
cache, out = sys.argv[1:]
todo, seen = ['RattleMiniProof.F0Final', 'RattleMiniProof.CatGoals', 'RattleMiniProof.CatInstance'], set()
while todo:
    m = todo.pop()
    if m in seen or not os.path.exists(f'{cache}/{m}.oantt'): continue
    seen.add(m)
    for line in open(f'{cache}/{m}.oantt', 'rb'):
        if not line.startswith(b'--@'): break
        w = line.decode(errors='replace').split()
        if len(w) > 2 and w[1] in ('import', 'saw'): todo.append(w[2])
        elif len(w) > 2 and w[1] == 'imports-written': todo += w[2:]
for m in ('F0Final', 'CatGoals', 'CatInstance', 'F0Pieces', 'CatHints'):
    assert 'RattleMiniProof.' + m in seen, 'not in the cache: ' + m
for m in seen: shutil.copy(f'{cache}/{m}.oantt', out)
print('mini modules in the closure:', len(seen))
P
  cp bootstrap/proof/src/F0Pieces.antt "$j/"
  [ "$program" != cat ] || cp "$tree/compiler/backend/aarch64/proofs/cat/instance.core.antt" "$j/"
  cp "$run/cat" "$j/cat.bytes"
  caches=()
  for c in bazel/checked_linux_logic compiler/backend_logic compiler/front_logic \
    $(for l in core os access global alloc heap std; do echo library/$l/$l.contracts.cache library/$l/$l.theorem.cache; done) \
    $(cd "$out/cat" && ls -d tests/programs/"$program"/*.theorem.cache tests/programs/"$program"/*.verdict.cache); do
    d=$out/cat/$c; case $c in compiler/*_logic) d=$out/drv/$c ;; esac
    [ -d "$d" ] || { echo "no cache $c"; exit 1; }; caches+=("$d")
  done
  if [ "$program" != cat ]; then
    : > "$j/empty.core.antt"
    (cd "$j" && "$core" --kernel new -j "${JOBS:-8}" --step-limit 400000000000 --memory-limit "${MEMORY:-13GiB}" \
      --allow-native-ext nat,char,string --allow-axioms Prim.Axiom.lem,Prim.Axiom.ac --show Program.theorem \
      "${caches[@]}" empty.core.antt) > "$j/out/listing.out" 2>&1 || { grep -m5 -E "^antt-core|rror" "$j/out/listing.out" | cut -c1-900; exit 1; }
    python3 -I "$here/instance.py" "$j/out/listing.out" "$program" > "$j/instance.core.antt"
  fi
  python3 -I "$here/final.py" "$j" "$j" $mode "${caches[@]}"
  mapfile -t layers < "$j/layers"
  shows=(); while read -r x; do shows+=(--show "$x"); done < "$j/shows"
  for n in $(cat "$j/cases"); do
    e=0 more=(); [ $n != final ] || more=("${shows[@]}")
    (cd "$j" && python3 -I "$here/final.py" timed "$core" --kernel "$kernel" -j "${JOBS:-8}" --step-limit 400000000000 \
      --memory-limit "${MEMORY:-13GiB}" --allow-native-ext nat,char,string --allow-axioms Prim.Axiom.lem,Prim.Axiom.ac \
      ${more[@]+"${more[@]}"} "${caches[@]}" "${layers[@]}" $n.core.antt) > "$j/out/$n.out" 2>&1 || e=$?
    echo "== $n ($kernel kernel): exit $e"; grep -E "^checked|^passed|^timed|^native|^kernel|^antt-core:" "$j/out/$n.out" | cut -c1-900 || true
    judge $n $e "$j/out/$n.out" || failed=1
  done
  [ $mode != record ] || python3 -I "$here/final.py" sha "$j/out/final.out" "$j" || failed=1
done
exit $failed
