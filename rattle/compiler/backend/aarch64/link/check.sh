#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh [PATH]: plain `antt check` of AArch64's `specs/` and `lemmas/` of the linker. No Bazel.
#
#   AGENT=<name> aarch64/link/check.sh [PATH]
#
# The project is `Rattle.link` as build/mounts-proofs (or build/mounts) has it, with the files of this
# folder in place of x86-64's (`lemmas/` map to `specs/Lemmas/`), with `aarch64/machine`'s `Reach.antt`,
# and with its numbers, read from `aarch64/machine/src/lib.rt`, in `Rattle.machine_constants` and in
# `link`'s types. PATH is a file or folder of that project's `src/`; without it, all of `src`. `proofs/`
# isn't checked: the mount has no goals for it. The kernel's model is `model/a64-linux`, generated in
# the scratch folder under x86-64's names (`X86`, `X86User`). Run it in the container, in the tree that
# `rattle-sync` has written.
#
# Environment: AGENT (needed), CHECK_DIR (default /home/dev/agents/$AGENT/link), MOUNTS, ANTT (default the
# release build in /work/rattle, which is only read), ANTT_CACHE_DIR (default the shared cache), JOBS (4),
# NO_CACHE=1 (reads and writes no cache). The exit status is 0 only if every declaration is admitted.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../../.." && pwd)
: "${AGENT:?set AGENT=<your name>, which names the scratch folder /home/dev/agents/<name>/link}"
scratch=${CHECK_DIR:-/home/dev/agents/$AGENT/link}
antt=${ANTT:-/work/rattle/rattle/build/cargo/release/antt}
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-/home/dev/agents/proof-shared/cache}
[ -x "$antt" ] || { echo "check.sh: no antt at $antt (set ANTT)" >&2; exit 2; }
if [ -z "${MOUNTS:-}" ]; then
  if [ -d "$root/build/mounts-proofs/link" ]; then MOUNTS=build/mounts-proofs; else MOUNTS=build/mounts; fi
fi
[ -d "$root/$MOUNTS/link" ] || {
  echo "check.sh: $root/$MOUNTS/link is missing: run rattle-sync, or bootstrap/mounts/generate.sh" >&2; exit 2; }
mkdir -p "$scratch"
exec 9> "$scratch/lock"
flock -n 9 || { echo "check.sh: another run of AGENT=$AGENT has $scratch" >&2; exit 2; }
rm -rf "$scratch/mounts"
python3 -B "$here/../model/a64-linux/generate.py" "$scratch/a64"

python3 -I - "$root" "$root/$MOUNTS" "$scratch/mounts" "$scratch/a64" <<'PY'
import json, os, re, sys

root, mounts, out, model = sys.argv[1:5]
a64 = f'{root}/compiler/backend/aarch64'


def project(name, changes, without=()):
    """Links to the files of the mounted crate `name`, but for the files in `changes`."""
    source = f'{mounts}/{name}'
    for folder, _, files in os.walk(f'{source}/src'):
        for file in files:
            path = os.path.relpath(os.path.join(folder, file), source)
            if path not in without:
                changes.setdefault(path, os.path.realpath(os.path.join(folder, file)))
    for path, content in changes.items():
        os.makedirs(os.path.dirname(f'{out}/{name}/{path}'), exist_ok=True)
        if isinstance(content, str):
            os.symlink(content, f'{out}/{name}/{path}')
        else:
            with open(f'{out}/{name}/{path}', 'wb') as file:
                file.write(content)
    with open(f'{source}/antt-project.json') as file:
        config = json.load(file)
    config['mounts'] = {k: v if v == '.' else os.path.normpath(os.path.join(source, v))
                        for k, v in config['mounts'].items()}
    return config


def write(name, config):
    with open(f'{out}/{name}/antt-project.json', 'w') as file:
        json.dump(config, file, indent=2)


with open(f'{a64}/machine/src/lib.rt') as file:
    machine = file.read()


def constant(name):
    number = r'(0x[0-9A-Fa-f]+|\d+)'
    found = re.search(rf'^pub const {name}: \w+ = \(?{number}(?: << (\d+))?\)?(?: - (\d+))?;', machine, re.M)
    if not found:
        sys.exit(f'check.sh: aarch64/machine has no number {name}')
    return (int(found[1], 0) << int(found[2] or 0)) - int(found[3] or 0)


types = 'from Prim.Native.Nat use ℕ\n' + ''.join(
    f'\nabbrev pub {name} : ℕ\n{name} = {constant(name)}\n'
    for name in ('ADDRESS_REACH', 'DIRECT_REACH'))
with open(f'{mounts}/machine_constants/src/Lib.antt') as file:
    library = file.read()
if 'mod types' not in library:
    library += 'pub mod types\n'
write('machine_constants', project('machine_constants', {
    'src/specs/Reach.antt': f'{a64}/machine/specs/Reach.antt',
    'src/types.antt': types.encode(),
    'src/Lib.antt': library.encode(),
}))

with open(f'{mounts}/link/src/types.antt') as file:
    types = file.read()
for name, constant_name in (('elf-format-EM_MACHINE', 'ELF_MACHINE'),
                            ('elf-format-R_RELATIVE', 'RELATIVE_RELOCATION'),
                            ('contents-PADDING', 'PADDING'), ('section-PAGE_BYTES', 'PAGE_BYTES')):
    types, count = re.subn(rf'^({name} = )\d+$', rf'\g<1>{constant(constant_name)}', types, flags=re.M)
    if count != 1:
        sys.exit(f'check.sh: the mounted types of link have no {name}')

changes = {'src/types.antt': types.encode()}
for kind, to in (('specs', 'src/specs'), ('lemmas', 'src/specs/Lemmas')):
    for folder, _, files in os.walk(f'{a64}/link/{kind}'):
        for file in files:
            path = os.path.join(folder, file)
            changes[f'{to}/{os.path.relpath(path, f"{a64}/link/{kind}")}'] = path
# `modules-proofs` mounts x86-64's `Lemmas.Stubs` for `baseline/linking`'s `Relinked`. It is about x86-64's stubs,
# and nothing of this library uses it: leave it out.
listed = f'{mounts}/link/src/specs/Lemmas.antt'
with open(listed, 'rb') as file:
    changes['src/specs/Lemmas.antt'] = file.read().replace(b'pub mod Stubs\n', b'')
config = project('link', changes, without=('src/specs/Lemmas/Stubs.antt',))
config['name'] = 'Mounted_link_a64'
config['mounts'].update({'X86': f'{model}/chip', 'X86User': f'{model}/user', 'A64': f'{a64}/model/a64'})
config['mounts']['Rattle.machine_constants'] = f'{out}/machine_constants'
write('link', config)
PY

path=${1:-src}
log=$scratch/check.log
status=0
(cd "$scratch/mounts/link" &&
  nice -n 19 "$antt" check -j "${JOBS:-4}" ${NO_CACHE:+--no-cache} "$path" > "$log" 2>&1) || status=$?
grep -E '^src/' "$log" | grep -vE ': (note|warning):|note\(s\) or warning' | cut -d';' -f1 | cut -c1-600 || true
if [ "$status" != 0 ] || grep -qE ' [1-9][0-9]* (rejected|with holes)|nothing of it was checked' "$log"; then
  echo "FAIL: link (antt status $status, see $log)" >&2
  exit 1
fi
echo "link: every declaration admitted"
