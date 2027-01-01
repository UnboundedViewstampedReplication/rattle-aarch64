#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh: plain `antt check` of the virtual crate, and of the proofs that rest on it. No Bazel.
#
#   aarch64/virtual/check.sh [TARGET[:PATH]...]
#
# Run it on ARM64 Linux in a checkout. It needs build/mounts (bootstrap/mounts/generate.sh writes it), and uses
# build/mounts-proofs instead where there is one (MOUNTS_OUT=build/mounts-proofs MOUNTS_EXTRA=modules-proofs
# bootstrap/mounts/generate.sh), which has the modules of the AArch64 proofs too. MOUNTS=build/mounts says which.
#
# TARGET is one of
#   types       the lists in `specs/Instructions.antt` and `baseline/refinement/specs/Instructions.antt` are
#               what `gen/generate_types.py` writes from `src/instruction.rt`
#   virtual     every declaration of this crate, mounted as `Rattle.assembler` with those types (the default)
#   tables      the specs and lemmas of the AArch64 table runtime (`tables/`), mounted as `Rattle.tables`
#   refinement  `Rattle.x64_refinement` as the overlay gives it, over this crate: the files of
#               `codegen/baseline/refinement`, and in place of those of the same path the files of
#               `baseline/refinement`, whose `lemmas/` map to `specs/Lemmas/`. Not part of `all`: build/mounts
#               holds only the bootstrap's part of the compiler's crates, so some modules don't load here. Its
#               check is Bazel's: bazel test //compiler/backend/aarch64/proofs/x64_refinement:x64_refinement_test
#   lowering    `lower_spec` against the emit layer's lowering, in GNU assembler (needs python3, as, ld, objcopy)
#   prepare     only the scratch folder, with no antt: for a library of proofs that mounts this crate. It
#               mounts $CHECK_DIR/mounts/assembler (this crate, as `Rattle.assembler`), $CHECK_DIR/mounts/a64_assembler
#               and $CHECK_DIR/ext/A64Small and the other libraries of the AArch64 proofs, which are the copies
#               that name them, and the other crates of $CHECK_DIR/mounts: take every mount from there, never
#               one of build/mounts-proofs besides, or antt refuses two libraries of one name
#   all         types, virtual and lowering
# PATH, after a colon, is a file or folder of that project's `src/`, as in `virtual:src/specs/Lowering.antt`
# or `refinement:src/specs/Internal/Prologue.antt`: only it is checked, with what it imports.
#
# The scratch tree is $CHECK_DIR (default build/check in rattle/): links to the files above, so
# that nothing is copied that is not generated, and nothing in it is committed. Its logs are in logs/.
#
# Environment: CHECK_DIR, ANTT (default the release build in antt/target), ANTT_CACHE_DIR (default
# build/antt-cache in rattle/), JOBS (4),
# NO_CACHE=1 (reads and writes no cache: what the evidence of a finished unit is), WARN=1 (also the
# warnings about unused names). Everything runs under `nice -n 19`.
#
# The exit status is 0 if every target is clean: no declaration refused, none with a hole, and no
# difference in the lists. antt's own verdict for a project also names the modules that it imports and
# that are refused (another unit's lemmas, say), which this says on a line of its own.

set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../../.." && pwd)
a64=$root/compiler/backend/aarch64
scratch=${CHECK_DIR:-$root/build/check}
antt=${ANTT:-$root/../antt/target/release/antt}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$root/build/antt-cache}
jobs=${JOBS:-4}
export LC_ALL=C

failed=0
fail() { echo "FAIL: $*" >&2; failed=1; }

targets=("$@")
all=
[ ${#targets[@]} -gt 0 ] || targets=(types virtual)
if [ "${targets[0]}" = all ]; then targets=(types virtual lowering); all=1; fi
for t in "${targets[@]}"; do
  case ${t%%:*} in types | virtual | tables | refinement | lowering | prepare) ;; *) echo "check.sh: no target ${t%%:*}" >&2; exit 2 ;; esac
done

[ -x "$antt" ] || { echo "check.sh: no antt at $antt (set ANTT)" >&2; exit 2; }
if [ -z "${MOUNTS:-}" ]; then
  if [ -d "$root/build/mounts-proofs/a64_assembler" ]; then MOUNTS=build/mounts-proofs; else MOUNTS=build/mounts; fi
fi
[ -d "$root/$MOUNTS/assembler" ] || {
  echo "check.sh: $root/$MOUNTS is missing: run bootstrap/mounts/generate.sh" >&2; exit 2; }
# The mounts follow the native assembler's types and what bootstrap/mounts says about types: they are out of
# date if one of those is newer. A change of the lists of modules matters less, and is only said.
newer() { (cd "$root" && find "$@" -type f -newer "$MOUNTS/a64_assembler/src/types.antt" | head -3); }
stale=$(newer compiler/backend/aarch64/assembler/src bootstrap/mounts/sources bootstrap/mounts/types.awk bootstrap/mounts/stand-ins)
[ -z "$stale" ] || {
  echo "check.sh: $MOUNTS is older than $(echo $stale | cut -d' ' -f1): run bootstrap/mounts/generate.sh" >&2; exit 2; }
later=$(newer bootstrap/mounts)
[ -z "$later" ] || echo "note: $MOUNTS is older than $(echo $later | cut -d' ' -f1), which lists modules: a module that it adds may be missing" >&2
mkdir -p "$scratch/logs"
exec 9> "$scratch/lock"
flock -n 9 || { echo "check.sh: another run has $scratch" >&2; exit 2; }

# ---- The lists of names

has() { local t; for t in "${targets[@]}"; do [ "${t%%:*}" = "$1" ] && return 0; done; return 1; }

generate_types() {
  rm -rf "$scratch/gen"
  python3 -B "$here/gen/generate_types.py" "$root" "$scratch/gen"
}

check_types() {
  echo "== types: the lists of names"
  local what file
  for what in "virtual:$here/specs/Instructions.antt" "refinement:$a64/baseline/refinement/specs/Instructions.antt"; do
    file=${what#*:}
    if cmp -s "$scratch/gen/Instructions.${what%%:*}.antt" "$file"; then
      echo "${file#"$root"/}: as generated"
    else
      diff -u "$file" "$scratch/gen/Instructions.${what%%:*}.antt" | head -30 || true
      fail "${file#"$root"/} is not what gen/generate_types.py writes from src/instruction.rt: run it with --install"
    fi
  done
}

# ---- The scratch projects

prepare() {
  rm -rf "$scratch/mounts" "$scratch/ext"
  # Everything that generate.sh wrote, as plain files (its links are relative to its own folder).
  cp -RL "$root/$MOUNTS" "$scratch/mounts"
  rm -rf "$scratch/mounts/assembler" "$scratch/mounts/a64_assembler" "$scratch/mounts/x64_refinement"
  python3 -B - "$root" "$scratch" "$here" "$MOUNTS" <<'PY'
import json, os, re, shutil, subprocess, sys

root, scratch, here, base = sys.argv[1:5]
mounts = f'{scratch}/mounts'
a64 = f'{root}/compiler/backend/aarch64'
x86_refinement = f'{root}/compiler/backend/codegen/baseline/refinement'
a64_refinement = f'{a64}/baseline/refinement'

# The libraries, as generate.sh finds them: a project's name and its folder.
library = {}
found = subprocess.run(
    ['find', '-L', 'logic', 'compiler', 'antt/lib', 'antt/port', '-name', 'antt-project.json', '-not', '-path', '*/tests/*'],
    cwd=root, capture_output=True, text=True, check=True).stdout.split()
for path in sorted(found):
    name = re.search(r'"name": *"([^"]*)"', open(f'{root}/{path}').read())
    if name:
        library.setdefault(name.group(1), os.path.dirname(f'{root}/{path}'))

# The mounts that generate.sh wrote name the libraries by a path from build/mounts: say them in full.
for crate in os.listdir(mounts):
    path = f'{mounts}/{crate}/antt-project.json'
    if os.path.exists(path):
        project = json.load(open(path))
        project['mounts'] = {k: (f'{root}/{v[9:]}' if v.startswith('../../../') else v) for k, v in project.get('mounts', {}).items()}
        json.dump(project, open(path, 'w'), indent=2)

# The libraries of the AArch64 proofs (A64, A64Small, ...) mount build/mounts-proofs, and those that mount
# one of them: they get a copy of their project file that mounts the crates of this scratch folder in its
# place, so that everything that names `Rattle.a64_assembler` names the same one.
# The libraries that have an AArch64 form (`aarch64/proofs/addresses.py`) take the place of x86-64's, by name,
# also in the mounts that generate.sh wrote.
replaced = {}
for directory, _, files in os.walk(f'{a64}/proofs'):
    x86 = f'{root}/compiler/backend/{os.path.relpath(directory, a64 + "/proofs")}'
    if 'antt-project.json' in files and os.path.exists(f'{x86}/antt-project.json'):
        name = json.load(open(f'{directory}/antt-project.json'))['name']
        replaced[os.path.realpath(x86)] = directory
        library[name] = directory
for crate in os.listdir(mounts):
    path = f'{mounts}/{crate}/antt-project.json'
    if os.path.exists(path):
        project = json.load(open(path))
        project['mounts'] = {k: replaced.get(os.path.realpath(os.path.join(f'{mounts}/{crate}', v)), v)
                             for k, v in project['mounts'].items()}
        json.dump(project, open(path, 'w'), indent=2)

mounted = {os.path.realpath(d): n for n, d in library.items()}
rewritten = set()
changed = True
while changed:
    changed = False
    for name, d in library.items():
        if name in rewritten:
            continue
        project = json.load(open(f'{d}/antt-project.json'))
        targets = [os.path.realpath(os.path.join(d, v)) for v in project.get('mounts', {}).values()]
        if any(f'/{b}/' in os.path.join(d, v) for v in project.get('mounts', {}).values() for b in ('build/mounts', 'build/mounts-proofs')) \
                or any(mounted.get(t) in rewritten or t in replaced for t in targets):
            rewritten.add(name)
            changed = True
for name in sorted(rewritten):
    d = library[name]
    project = json.load(open(f'{d}/antt-project.json'))
    out = {}
    for key, v in project.get('mounts', {}).items():
        target = os.path.normpath(os.path.join(d, v))
        for prefix in (f'{root}/build/mounts-proofs/', f'{root}/build/mounts/'):
            if target.startswith(prefix):
                target = f'{mounts}/{target[len(prefix):]}'
        target = replaced.get(os.path.realpath(target), target)
        owner = mounted.get(os.path.realpath(target))
        out[key] = f'{scratch}/ext/{owner}' if owner in rewritten else target
    os.makedirs(f'{scratch}/ext/{name}', exist_ok=True)
    project['mounts'] = out
    json.dump(project, open(f'{scratch}/ext/{name}/antt-project.json', 'w'), indent=2)
    if not os.path.lexists(f'{scratch}/ext/{name}/src'):
        # Folders, and a link for each file: antt refuses a source folder that is a link to the real one.
        os.makedirs(f'{scratch}/ext/{name}/src')
        subprocess.run(['cp', '-rs', f'{os.path.realpath(d)}/src/.', f'{scratch}/ext/{name}/src/'], check=True)
for name in rewritten:
    library[name] = f'{scratch}/ext/{name}'
# The mounts that generate.sh wrote take the copies too, or antt would see two libraries of one name.
for crate in os.listdir(mounts):
    path = f'{mounts}/{crate}/antt-project.json'
    if os.path.exists(path):
        project = json.load(open(path))
        for k, v in project['mounts'].items():
            owner = mounted.get(os.path.realpath(os.path.join(f'{mounts}/{crate}', v)))
            if owner in rewritten:
                project['mounts'][k] = library[owner]
        json.dump(project, open(path, 'w'), indent=2)


def link(source, destination):
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    assert not os.path.lexists(destination), f'{destination} is there already'
    os.symlink(source, destination)


def antt_files(folder):
    out = set()
    for directory, _, files in os.walk(folder):
        out.update(os.path.relpath(f'{directory}/{f}', folder) for f in files if f.endswith('.antt'))
    return out


def write_project(crate):
    """antt-project.json for the crate's `src`: a mount for each name that its files use."""
    crates = re.compile(r'\bRattle\.([a-z0-9_]+)\.')
    words = re.compile(r'\b([A-Za-z][A-Za-z0-9_]*)\.(?=[A-Za-z])')
    names = set()
    others = set()
    for directory, _, files in os.walk(f'{mounts}/{crate}/src', followlinks=True):
        for f in files:
            if f.endswith('.antt'):
                text = open(f'{directory}/{f}', encoding='utf-8').read()
                names.update(crates.findall(text))
                others.update(words.findall(text))
    entries = {f'Rattle.{crate}': '.'}
    for name in sorted(names):
        if name != crate and os.path.isdir(f'{mounts}/{name}'):
            entries[f'Rattle.{name}'] = f'../{name}'
    for name in sorted(others & library.keys()):
        if not name.startswith('Rattle.'):
            entries[name] = library[name]
    json.dump({'name': f'Mounted_{crate}', 'mounts': entries, 'native-extensions': ['nat', 'char', 'string']},
              open(f'{mounts}/{crate}/antt-project.json', 'w'), indent=2)


def crate_of(crate, specs, lemmas, types):
    """A project of a crate's `specs/` and `lemmas/`, which are `src/specs/` and `src/specs/Lemmas/`."""
    src = f'{mounts}/{crate}/src'
    os.makedirs(src)
    open(f'{src}/Lib.antt', 'w').write('pub mod specs\npub mod types\n')
    shutil.copy(types, f'{src}/types.antt')
    top = []
    for f in sorted(antt_files(specs)):
        if f != 'Lib.antt':
            if os.path.dirname(f) == '':
                top.append(f[:-5])
            link(f'{specs}/{f}', f'{src}/specs/{f}')
    for f in sorted(antt_files(lemmas)):
        link(f'{lemmas}/{f}', f'{src}/specs/Lemmas/{f}')
    open(f'{src}/specs.antt', 'w').write(''.join(f'pub mod {m}\n' for m in sorted(top)))


# The virtual crate, as the crate named `assembler`, with the types that gen/ writes.
crate_of('assembler', f'{here}/specs', f'{here}/lemmas', f'{scratch}/gen/types.antt')

# The native crate, in full: the virtual crate's `Loaded` is its `Loaded`. Its types are as generate.sh wrote them.
crate_of('a64_assembler', f'{a64}/assembler/specs', f'{a64}/assembler/lemmas', f'{root}/{base}/a64_assembler/src/types.antt')

# The refinement crate: x86-64's files, and those of the A64 folder in place of the ones of the same path.
src = f'{mounts}/x64_refinement/src'
os.makedirs(src)
open(f'{src}/Lib.antt', 'w').write('pub mod specs\n')
for kind, target in (('specs', 'specs'), ('lemmas', 'specs/Lemmas')):
    old, new = antt_files(f'{x86_refinement}/{kind}'), antt_files(f'{a64_refinement}/{kind}')
    for f in sorted(old | new):
        origin = f'{a64_refinement}/{kind}/{f}' if f in new else f'{x86_refinement}/{kind}/{f}'
        destination = f'{src}/specs.antt' if (kind, f) == ('specs', 'Lib.antt') else f'{src}/{target}/{f}'
        link(origin, destination)
crates = ['assembler', 'a64_assembler', 'x64_refinement']


# The AArch64 table runtime, as `Rattle.tables` and `Rattle.table_listings`: all of `tables/specs` and
# `tables/lemmas`, with the types that generate.sh wrote (`bootstrap/mounts/sources-proofs`).
for crate, folder in (('table_listings', None), ('tables', f'{a64}/tables')):
    types = f'{root}/{base}/{crate}/src/types.antt'
    shutil.rmtree(f'{mounts}/{crate}', ignore_errors=True)
    if folder is None:
        os.makedirs(f'{mounts}/{crate}/src')
        open(f'{mounts}/{crate}/src/Lib.antt', 'w').write('pub mod types\n')
        shutil.copy(types, f'{mounts}/{crate}/src/types.antt')
    else:
        crate_of(crate, f'{folder}/specs', f'{folder}/lemmas', types)
    crates.append(crate)
for crate in crates:
    write_project(crate)
print(f'projects: assembler ({len(antt_files(mounts + "/assembler/src"))} files), '
      f'a64_assembler ({len(antt_files(mounts + "/a64_assembler/src"))}), '
      f'x64_refinement ({len(antt_files(mounts + "/x64_refinement/src"))})')
PY
}

# ---- antt

# run PROJECT LABEL PATH: antt check, and the lines that matter. The log is $scratch/logs/LABEL.log.
run() {
  local project=$1 label=$2 path=$3 log="$scratch/logs/$2.log" status=0
  echo "== $label: antt check $path in $project ($(date +%H:%M:%S))"
  (cd "$scratch/mounts/$project" &&
    nice -n 19 "$antt" check -j "$jobs" ${NO_CACHE:+--no-cache} "$path" > "$log" 2>&1) || status=$?
  # The lines about the project's own files; and the rest of antt's, which are about what it imports.
  awk -v warn="${WARN:-0}" '
    /^[^ ]/ {
      show = ($0 ~ /^src\//) && ($0 !~ /note: .* note\(s\) or warning/) && (warn == 1 || $0 !~ /warning: .*(brought in here|take (it|them) off)/)
      if ($0 ~ /^src\/[^ :]*: [0-9]+ declaration\(s\) admitted/) { sub(/;.*/, ""); print; show = 0; next }
      if ($0 ~ /^src\/[^ :]*: module .* has errors/) show = 1
    }
    show' "$log" | cut -c1-1600
  local others
  others=$(grep -vE '^(src/|[[:space:]])' "$log" | grep -vE '^$' | tail -4 || true)
  [ -z "$others" ] || { echo "-- antt, beyond the project's own files:"; echo "$others" | cut -c1-600; }
  if grep -E '^src/[^ ]*: [0-9]+ declaration.* [1-9][0-9]* (rejected|with holes)' "$log" > /dev/null; then
    fail "$label: a declaration is refused or has a hole (see $log)"
  elif grep -E '^src/[^ :]*:[0-9]+:[0-9]+: Scope: module .*(not found|has no|has errors)' "$log" > /dev/null; then
    local unloaded
    unloaded=$(grep -E '^src/[^ :]*:[0-9]+:[0-9]+: Scope: module .*(not found|has no|has errors)' "$log" | cut -d: -f1 | sort -u | wc -l)
    fail "$label: $((unloaded)) modules don't load, and what rests on them wasn't checked (see $log)"
  elif grep -E '^src/[^ :]*:[0-9]+:[0-9]+: [A-Za-z]+:' "$log" | grep -v warning > /dev/null; then
    fail "$label: antt reports an error (see $log)"
  elif [ "$status" != 0 ]; then
    echo "note: $label: antt ended with status $status, and no file of the project is refused: the modules it imports are (see $log)"
  else
    echo "$label: every declaration admitted"
  fi
}

generate_types
has types && check_types
if has virtual || has tables || has refinement || has lowering || has prepare; then
  prepare
fi
for t in "${targets[@]}"; do
  path=src
  [[ $t = *:* ]] && path=${t#*:}
  case ${t%%:*} in
    prepare) echo "== prepare: $scratch/mounts and $scratch/ext are the projects to mount" ;;
    virtual) run assembler virtual "$path" ;;
    tables) run tables tables "$path" ;;
    refinement) run x64_refinement refinement "$path" ;;
    lowering)
      echo "== lowering: lower_spec against lower.rt, in GNU assembler"
      rm -rf "$scratch/lowering"
      mkdir -p "$scratch/lowering/src"
      cat > "$scratch/lowering/antt-project.json" <<END
{
  "name": "lowering_test",
  "mounts": {
    "Rattle.assembler": "$scratch/mounts/assembler",
    "RattleIntegers": "$root/logic/semantics/integers",
    "native": "$root/antt/lib/native",
    "std": "$root/antt/lib"
  },
  "native-extensions": ["nat", "char", "string"]
}
END
      echo 'pub mod Test' > "$scratch/lowering/src/Lib.antt"
      ANTT=$antt WORK=$scratch/lowering-work nice -n 19 python3 -B "$here/tests/lowering/check.py" "$scratch/lowering" \
        || fail "lowering: lower_spec and lower.rt differ"
      ;;
  esac
done

if [ "$failed" = 0 ]; then echo "check.sh: clean"; else echo "check.sh: FAILED" >&2; fi
[ -z "$all" ] || echo "not checked here: refinement; run bazel test --define=a64_logic=on //compiler/backend/aarch64/proofs/x64_refinement:x64_refinement_test"
exit "$failed"
