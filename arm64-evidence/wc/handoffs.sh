#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# handoffs.sh: change one byte of the input and one of the output of the proved baseline builder, on
# AArch64 Linux, and see what notices each. HANDOFFS.md says what is proved and what is not.
# It builds cat's file of MIR with Bazel, and the proved builder unless DRIVER names one.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
driver=//compiler/backend/aarch64/baseline_driver/verified:verified
(
  cd "$root/rattle"
  if [ -z "${DRIVER:-}" ]; then
    bazel build --define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on \
      --remote_download_outputs=all "$driver"
    cp -L "$(bazel cquery --define=a64_logic=on --define=a64_assembler=on --define=a64_quick=on \
      --output=files "$driver")" "$d/driver"
  else
    cp "$DRIVER" "$d/driver"
  fi
  bazel build --norun_validations --remote_download_outputs=all //tests/programs/cat:cat.baseline
  bazel aquery --output=jsonproto //tests/programs/cat:cat.baseline > "$d/aquery.json"
  command=$(python3 -I compiler/backend/aarch64/proofs/cat/mir.py "$d/aquery.json" "$d/cat.mir")
  cd "$(bazel info execution_root)"
  eval "$command"
) >&2

cat > "$d/handoffs.py" <<'PY'
import hashlib
import subprocess
import sys
from pathlib import Path

STATE = 0x8f3ad52c69e41b7d
d = Path(sys.argv[1])
mir = (d / 'cat.mir').read_bytes()


def build(data):
    return subprocess.run([d / 'driver'], input=data, capture_output=True, timeout=600)


def changed(data, at):
    return data[:at] + bytes([data[at] ^ 1]) + data[at + 1:]


def sealed(data):
    """The same bytes with their checksum at the end (compiler/encoding/src/checksum.rt)."""
    data, keep = data[:-8], (1 << 64) - 1

    def mix(state, word):
        x = state ^ (word * 0xd6b14c937e25a8f7 & keep)
        return ((x << 29 | x >> 35) & keep) * STATE & keep

    lanes = [STATE] * 4
    padded = data + bytes(32 - len(data) % 32)
    for at in range(0, len(padded), 8):
        lanes[at // 8 % 4] = mix(lanes[at // 8 % 4], int.from_bytes(padded[at:at + 8], 'little'))
    found = len(data)
    for lane in lanes:
        found = mix(found, lane)
    return data + found.to_bytes(8, 'little')


def runs(data):
    program = d / 'program'
    program.write_bytes(data)
    program.chmod(0o755)
    return subprocess.run([program], input=b'hello\n', capture_output=True, timeout=60)


def show(label, data):
    print(f'{label}: {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}')


first = build(mir)
assert first.returncode == 0, first.stderr
output = first.stdout
assert build(mir).stdout == output, 'the builder gave other bytes the second time'
assert runs(output).stdout == b'hello\n'
show('MIR', mir)
show('executable', output)

refused = build(changed(mir, 0))
assert refused.returncode != 0 and not refused.stdout
print(f'PASS MIR byte 0 changed: the builder refuses it: {refused.stderr.decode().strip()}')

places = range(len(mir) // 500, len(mir), len(mir) // 500)
for at in places:
    assert build(changed(mir, at)).returncode != 0, f'MIR byte {at} changed: accepted'
print(f'PASS {len(places)} more MIR bytes, spread over the file, changed one at a time: all refused')

# The file's last eight bytes are a checksum of the others, so who changes a byte on purpose sets it anew.
assert sealed(mir) == mir, 'the checksum is not the one of compiler/encoding/specs/Checksum.antt'
for at in places:
    other = build(sealed(changed(mir, at)))
    if other.returncode == 0 and other.stdout != output:
        break
else:
    sys.exit('no change with a new checksum is accepted and changes the output')
print(f'PASS MIR byte {at} changed, with a new checksum: the builder ACCEPTS it, status 0, and writes '
      'other bytes. It does not notice. Only the hash of the MIR, or of the executable, differs.')

for label, at in (('4096, in the code', 4096), (f'{len(output) - 2}, near the end', len(output) - 2)):
    bad = changed(output, at)
    assert bad != build(mir).stdout
    print(f'PASS executable byte {label} changed: comparing with a second build refuses it')
ran = runs(changed(output, len(output) - 2))
assert ran.returncode == 0 and ran.stdout == b'hello\n'
print('PASS the changed file near the end still runs and copies its input: Linux does not notice')
PY
python3 -I "$d/handoffs.py" "$d"
