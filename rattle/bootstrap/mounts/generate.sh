#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified for the independent Linux AArch64 port by parasxos, 2026-12-22.
# generate.sh: writes build/mounts, which lets plain antt load the crates' specs that the backend and its proof use.

set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/../.."
export LC_ALL=C
here=bootstrap/mounts out=${MOUNTS_OUT:-build/mounts}
# MOUNTS_EXTRA names a second list of roots in this folder, such as modules-proofs, for a mount of more modules than the
# backend needs. The bootstrap gives neither, so it mounts what it always has.
source bootstrap/steps.sh

# The crates' folders and types: with MOUNTS_EXTRA, those of sources-proofs too.
sources() { cat $here/sources ${MOUNTS_EXTRA:+$here/sources-proofs}; }

# replace NEW OLD: an unchanged folder stays as it is, since another antt may be reading it.
replace() {
  if diff --recursive --brief --no-dereference "$1" "$2" &> /dev/null; then rm -rf "$1"; else rm -rf "$2"; mv "$1" "$2"; fi
}

# ---- The model of x86, and its table of system calls

# The lock's sums leave out the license headers, so those are kept where antt doesn't read them, in HEADERS.
write_model() {
  local sum file to
  while read -r sum file; do
    to=$1/${file%%/*}/${file#*/*/*/}
    mkdir -p "${to%/*}"
    { echo "${to#"$1"/}:"; model_header "$file"; echo; } >> "$1/HEADERS"
    model_body "$file" > "$to"
    echo "$sum  $to"
  done < compiler/backend/refinement/model/source/model.lock | sha256sum --check --strict --quiet
}

mkdir -p build
rm -rf build/{x86-model,call-table}.new $out.new
write_model build/x86-model.new
replace build/x86-model{.new,}
write_call_table build/call-table.new/src
replace build/call-table{.new,}

# ---- Types and constants

# constants PREFIX FILE: its unsigned ones. Each stays a variable of the shell, for later ones to use.
constants() {
  local name value arithmetic='^[A-Za-z0-9_ ()<*/+-]+$'
  # A machine constant that the file takes under another name.
  while read -r name value; do
    [ -z "${!value:-}" ] || printf -v "$name" %d "${!value}"
  done < <(sed -En 's/^use machine_constants::([A-Z0-9_]+) as ([A-Z0-9_]+);$/\2 \1/p' "$2")
  while read -r name value; do
    [[ $value =~ $arithmetic ]] || { echo "$2: can't compute $name" >&2; exit 1; }
    printf -v "$name" %d $((value))
    ((${!name} >= 0)) || { echo "$2: $name needs over 63 bits" >&2; exit 1; }
    printf '\nabbrev pub %s : ℕ\n%s = %d\n' "$1$name" "$1$name" "${!name}"
  done < <(sed -En 's/ as [a-z0-9]+//g; s/u32::MAX/((1<<32)-1)/; s/i32::MAX/((1<<31)-1)/; s/i64::MAX/((1<<62)-1+(1<<62))/
    :digits; s/\b((0x)?[0-9a-f]+)_([0-9a-f])/\1\3/; t digits
    s/^(pub )?const ([A-Z0-9_]+): u[a-z0-9]+ = (.*);$/\2 \3/p' "$2")
}

# known FILE: those of its unsigned constants that the shell can compute, as variables for later
# constants to use. It writes nothing, and passes over the rest.
known() {
  local name value
  while read -r name value; do
    if [[ $value =~ ^[A-Za-z0-9_\ ()\<*/+-]+$ ]]; then printf -v "$name" %d $((value)) 2> /dev/null || true; fi
  done < <(sed -En 's/ as [a-z0-9]+//g
    :digits; s/\b((0x)?[0-9a-f]+)_([0-9a-f])/\1\3/; t digits
    s/^(pub )?const ([A-Z0-9_]+): u[a-z0-9]+ = (.*);$/\2 \3/p' "$1")
}

# The prefix of a file's names.
prefix() {
  local path=${1#src/}
  [ "$path" = lib.rt ] || tr / - <<< "${path%.rt}-"
}

write_types() {
  local crate=$1 kind file names
  printf 'from Prim.Native.Nat use ℕ\nfrom RattleIntegers.Integer use ℤ\nfrom std.Bool use Bool\nfrom std.List use List\n'
  grep -sE '^(from|use) ' $here/stand-ins/$crate/types.antt || true
  { grep "^$crate types " <(sources) || true; } | while read -r _ _ file names; do
    echo "#file $(prefix $file). $names"
    cat ${folder[$crate]}/$file
  done | awk -f $here/types.awk
  grep -svE '^(from|use) ' $here/stand-ins/$crate/types.antt || true
  constants '' compiler/limits/src/lib.rt > /dev/null
  # The link crate's constants name the x86-64 machine's, as the proof's do.
  known compiler/backend/machine/src/lib.rt
  while read -r _ _ file; do
    constants "$(prefix $file)" ${folder[$crate]}/$file
  done < <(grep "^$crate constants " <(sources))
}

# ---- Modules

declare -A folder library seen
while read -r crate kind path; do
  [ "$kind" != folder ] || folder[$crate]=$path
done < <(sources)
while read -r file; do
  name=$(grep -om1 '"name": *"[^"]*' "$file" | sed 's/.*"//')
  [ -z "${library[$name]:-}" ] || { echo "${file%/*} and ${library[$name]} are both named $name" >&2; exit 1; }
  library[$name]=${file%/*}
done < <(find -L logic compiler antt/lib antt/port -name antt-project.json -not -path '*/tests/*' -not -path '*/aarch64/proofs/*')

# locate CRATE PATH: the file of a module of specs/, if there is one.
locate() {
  local it
  for it in $here/stand-ins/$1/specs/$2.antt ${folder[$1]}/specs/$2.antt ${folder[$1]}/lemmas/${2#Lemmas/}.antt; do
    if [ -f $it ] && [[ $it != ${folder[$1]}/lemmas/* || $2 = Lemmas/* ]]; then echo $it; return; fi
  done
}

# add CRATE NAME...: links the module that this path ends in, and all that it uses.
add() {
  local crate=$1 path= file= found part
  [ "${folder[$crate]:-}" ] || { echo "$crate has no folder in $here/sources" >&2; exit 1; }
  for part in "${@:2}"; do
    found=$(locate $crate $path${path:+/}$part)
    [ "$found" ] || break
    path+=${path:+/}$part file=$found
  done
  [ "$file" ] && [ -z "${seen[$crate/$path]:-}" ] || return 0
  seen[$crate/$path]=$file
  follow $crate "$path" $file
}

follow() {
  local it
  for it in $(grep -oE '\bRattle\.[a-z0-9_]+\.specs[.A-Za-z0-9]*' $3 | sort -u); do
    it=${it#Rattle.}
    add ${it%%.*} $(tr . ' ' <<< "${it#*.specs}")
  done
  for it in $(sed -En 's/^(pub )?mod (\w+)( +--.*)?$/\2/p' $3); do add $1 ${2//\// } $it; done
}

for module in $(cat $here/modules ${MOUNTS_EXTRA:+$here/$MOUNTS_EXTRA} | grep -v '^#'); do
  add ${module%%.*} $(tr . ' ' <<< "${module#*.}")
done

# A module that is only on the way to another just declares it.
for module in "${!seen[@]}"; do
  crate=${module%%/*} path=specs/${module#*/}
  src=$out.new/$crate/src
  mkdir -p "$(dirname $src/$path)"
  ln -s "$(realpath --relative-to="$(dirname $out/$crate/src/$path)" -m ${seen[$module]})" $src/$path.antt
  while [[ $path = */* ]]; do
    parent=${path%/*}
    [ "${seen[$crate/${parent#specs/}]:-}" ] || echo "$src/$parent.antt pub mod ${path##*/}"
    path=$parent
  done
done | sort -u | while read -r file line; do echo "$line" >> $file; done

for crate in "${!folder[@]}"; do
  src=$out.new/$crate/src
  mkdir -p $src
  if grep -q "^$crate \(types\|constants\) " <(sources); then write_types $crate > $src/types.antt; fi
  find $src -maxdepth 1 -name '*.antt' -printf 'pub mod %f\n' | sed 's/\.antt$//' | sort > $out.new/Lib.antt
  mv $out.new/Lib.antt $src/Lib.antt
  {
    printf '{\n  "name": "Mounted_%s",\n  "mounts": {\n    "Rattle.%s": "."' $crate $crate
    { grep -RhoE '\bRattle\.[a-z0-9_]+\.|\b(Rattle[A-Za-z0-9]+|A64[A-Za-z]*|X86|X86User|std|native|text|reals|mathlib|seplogic)\.[A-Z]' $src || true; } |
      sed -E 's/\.[A-Z]?$//' | sort -u | while read -r name; do
      if [[ $name = Rattle.* ]]; then
        [ $name = Rattle.$crate ] || printf ',\n    "%s": "../%s"' $name ${name#Rattle.}
      elif [ "${library[$name]:-}" ]; then
        printf ',\n    "%s": "../../../%s"' $name ${library[$name]}
      fi
    done
    printf '\n  },\n  "native-extensions": ["nat", "char", "string"]\n}\n'
  } > $out.new/$crate/antt-project.json
done

# ---- The runtime's routines, as data

src=$out.new/listing/src
mkdir -p $src
ln -s ../../../../$here/listing/Listing.antt $src
for module in Inputs Launch Routines Vdso; do
  sed 's/Rattle\.assembler\.specs\.Assembler\b/RattleListing.Listing/; s/Rattle\.runtime\.specs\./RattleListing./' \
    ${folder[runtime]}/specs/$module.antt > $src/$module.antt
done
printf 'pub mod %s\n' Inputs Launch Listing Routines Vdso > $src/Lib.antt
sed 's/Mounted_runtime/RattleListing/; /"Rattle.runtime"/d' $out.new/runtime/antt-project.json > $out.new/listing/antt-project.json

replace $out{.new,}
