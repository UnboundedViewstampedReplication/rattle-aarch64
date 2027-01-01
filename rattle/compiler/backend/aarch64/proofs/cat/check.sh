#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# check.sh DIR: builds cat's verdict and the driver's proof from this tree, keeps their checked terms under DIR, and has
# antt-core check `instance.core.antt` on them. It ends with status 0 and the line "check: PASS" only if antt-core
# passes, and `Program.theorem` (of cat's build) and `Instance.theorem` name the same crates and `main`, with no axioms.
# DIR is emptied. ANTT_CORE names the checker (default: antt/target/release/antt-core).
set -euo pipefail
export LC_ALL=C
die() { echo "check: FAIL: $*" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../../../.." && pwd)
antt=${ANTT_CORE:-$root/../antt/target/release/antt-core}
[ -x "$antt" ] || die "no antt-core at $antt (in antt/: cargo build --release -p antt-core)"
antt=$(cd "$(dirname "$antt")" && pwd)/antt-core
O=${1:?usage: check.sh DIR}
mkdir -p "$O"; O=$(cd "$O" && pwd)
[ -z "$(ls -A "$O")" ] || [ -e "$O/.check" ] || die "$O isn't empty and no earlier run made it"
chmod -R u+w "$O"; rm -rf "${O:?}"/*; : > "$O/.check"
cd "$root"

# The next build writes over the first one's files, so each build's are copied at once.
keep() { # NAME
  local bin c
  bin=$(cd "$(bazel info bazel-bin)" && pwd)
  mkdir -p "$O/$1"
  (cd "$bin" && find . -maxdepth 8 -type d \( -name '*.contracts.cache' -o -name '*.theorem.cache' \
    -o -name '*.typing.cache' -o -name '*.verdict.cache' -o -name '*_logic' \) | sed 's|^\./||') |
    while read -r c; do mkdir -p "$O/$1/$(dirname "$c")"; cp -rL --no-preserve=mode "$bin/$c" "$O/$1/$c"; done
}

echo "check: 1/3 cat's verdict"
bazel test --remote_download_outputs=all --norun_validations //tests/programs/cat:cat.baseline_test
keep cat
echo "check: 2/3 the driver's proof and the code generator's"
bazel test --remote_download_outputs=all --norun_validations --define=a64_logic=on \
  //compiler/backend/aarch64/proofs/cat:a64_cat_test //compiler/backend/aarch64/proofs/codegen:codegen_test
keep drv
bazel cquery --define=a64_logic=on --output=graph --nograph:factored 'deps(//compiler/backend/aarch64/proofs/cat:a64_cat)' > "$O/graph"
(cd "$O/drv" && find . -type d \( -name '*.cache' -o -name '*_logic' \) | sed 's|^\./||') > "$O/have"
python3 -I "$here/order.py" "$O/graph" "$O/have" > "$O/drv.order"

echo "check: 3/3 antt-core on instance.core.antt"
# The caches that cat's verdict rests on, in their order; then those of the driver's proof.
libraries='core os access global alloc heap std'
order=(bazel/checked_linux_logic compiler/backend_logic compiler/front_logic)
for l in $libraries; do order+=(library/$l/$l.contracts.cache library/$l/$l.theorem.cache); done
order+=(tests/programs/cat/cat.baseline.theorem.cache tests/programs/cat/cat.baseline.verdict.cache)
caches=()
for c in "${order[@]}"; do
  # The compiler's logic has to be that of the proof view, which the driver was proved in.
  if [[ $c = compiler/*_logic ]]; then from=drv; else from=cat; fi
  [ -d "$O/$from/$c" ] || die "no cache $from/$c"
  caches+=("$O/$from/$c")
done
while read -r c; do
  [[ " ${order[*]} " = *" $c "* ]] || caches+=("$O/drv/$c")
done < "$O/drv.order"
echo "check: ${#caches[@]} caches"
cp "$here/instance.core.antt" "$O/"
cd "$O"
"$antt" --kernel new -j 4 --step-limit 400000000000 --memory-limit 32GiB \
  --allow-native-ext nat,char,string --allow-axioms Prim.Axiom.lem,Prim.Axiom.ac \
  --show Program.theorem --show Instance.theorem "${caches[@]}" instance.core.antt > instance.out 2>&1 ||
  { tail -5 instance.out | cut -c1-600 >&2; die "antt-core failed; its output is $O/instance.out"; }
[ "$(tail -n 1 instance.out)" = passed ] || die "antt-core's last line is not 'passed'"
[ "$(grep -cE '^checked: [1-9][0-9]* items?$' instance.out)" = 1 ] || die "no single 'checked: N items' line"
# The crates (in order) and the id of `main` of the one line of FILE that states NAME, into OUT.crates and OUT.main.
parts() { # FILE NAME OUT
  local line
  line=$(grep -E "^(sealed )?\"$2\" [:{]" "$1") || die "$1 does not state $2"
  [ "$(wc -l <<< "$line")" = 1 ] || die "$1 states $2 more than once"
  grep -oE '"Quoted-[^"]*\.code"' <<< "$line" > "$3.crates" || die "$2 names no crate"
  sed -E 's/max_type_depth = \(?\\nat [0-9]+\)?//' <<< "$line" | grep -oE '\\nat [0-9]+' | cut -c6- > "$3.main" || die "$2 has no id of main"
  [ "$(wc -l < "$3.main")" = 1 ] || die "$2 has more than one number where the id of main belongs"
}
parts instance.core.antt Instance.theorem asked
for name in Program.theorem Instance.theorem; do
  parts instance.out "$name" "$name"
  after=$(grep -A1 -E "^(sealed )?\"$name\" [:{]" instance.out | sed -n 2p)
  [[ $after == "-- it rests on "*"; axioms: none" ]] || die "$name: axioms are not 'none': $after"
  cmp -s "$name.crates" asked.crates || die "$name: its crates are not those of instance.core.antt"
  cmp -s "$name.main" asked.main || die "$name: its main is not that of instance.core.antt"
  echo "check: $name: $(wc -l < "$name.crates") crates, main $(cat "$name.main"), ${after#-- }"
done
echo "check: PASS"
