#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# LIB=BAZEL-BIN check.sh [NAME...]: proves each program here from the library's contracts, and expects each
# NAME_wrong to be refused with the line in its expected.txt. It runs no Bazel.
#   LIB     a bazel-bin with the library's interfaces and contracts and the checked logic (required)
#   RATTLE  the compiler that built them (default: the workspace's build/rattle)
#   OUT     where logs and theorems go (default: a new folder)
set -u
LIB=${LIB:?the bazel-bin that has the library} LSRC=${LSRC:-${LIB%/bazel-bin}}
RATTLE=${RATTLE:-$LSRC/build/rattle}
OUT=${OUT:-$(mktemp -d)}
T=$(cd "$(dirname "$0")" && pwd); mkdir -p "$OUT"
# Each library of the logic, from the hash list, which has them in the order of their imports.
logic=()
for name in $(awk '{print $1}' "$LIB/bazel/linux_logic.hashes"); do
  case $name in
    std) d=antt/lib/src ;;
    native) d=antt/lib/native/src ;; text) d=antt/lib/native-text/src ;; reals) d=antt/lib/reals/src ;;
    collections) d=antt/port/collections/src ;; seplogic) d=antt/port/seplogic/src ;;
    RattleCallTable) # Bazel writes this one, from the model (logic/linux/table).
      t=$(readlink "${LIB%/bazel-bin}/bazel-out"); d=${TABLE:-${t%/execroot/*}/external/+call_table+call_table/src}; logic+=(--logic "$name=$d"); continue ;;
    *) label=$(grep -rhoE "\"//[^\"]+(:[a-z0-9-]+)?\": \"$name\"" "$LSRC/bazel/BUILD.bazel" "$LSRC/compiler/BUILD.bazel" | head -1 | cut -d'"' -f2); label=${label#//}; d=${label%%:*}/src ;;
  esac
  [ -d "$LSRC/$d" ] || { echo "no folder for the logic's $name ($d)" >&2; exit 2; }
  logic+=(--logic "$name=$LSRC/$d")
done
L=$LIB/library
deps=()
for c in core std; do deps+=(--interface $L/$c/$c.rti); done
contracts=()
for c in core access global alloc heap os std; do [ -f $L/$c/$c.contracts ] && contracts+=(--contracts $L/$c/$c.contracts); done
fail=0
[ $# -gt 0 ] || set -- $(cd "$T" && ls -d */ | tr -d /)
for p in "$@"; do
  dir=$T/$p; antt=()
  for f in "$dir"/proofs/*.antt; do antt+=(--antt "$(basename $f)=$f"); done
  mkdir -p "$OUT/$p"; rm -f "$OUT/$p/theorem"; s=$(date +%s)
  /usr/bin/time -f '%M' -o "$OUT/$p/rss" timeout 1800 nice -n 19 "$RATTLE" theorem --crate-name "${p%%_wrong}" --threads 4 \
    "${logic[@]}" --logic-hashes "$LIB/bazel/linux_logic.hashes" --checked-logic "$LIB/bazel/checked_linux_logic" \
    "${deps[@]}" "${contracts[@]}" "${antt[@]}" --untracked ${TRIAL:+--trial} --output "$OUT/$p/theorem" "$dir/src/main.rt" > "$OUT/$p/log" 2>&1
  e=$?; t=$(($(date +%s)-s)); gb=$(awk 'END{printf "%.1f", $1/1048576}' "$OUT/$p/rss")
  if [ -f "$dir/expected.txt" ]; then
    if [ $e != 0 ] && grep -qF -- "$(cat $dir/expected.txt)" "$OUT/$p/log"; then r="refused as expected"; else r="FAIL: exit $e, expected a refusal with: $(cat $dir/expected.txt)"; fail=1; fi
  elif [ $e = 0 ]; then r="proved"; else r="FAIL: exit $e"; fail=1; fi
  echo "$p: $r (${t}s, $gb GB, log $OUT/$p/log)"
done
exit $fail
