#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh: checks what the Linux model `model/a64-linux` says against the Linux it runs on. It runs
# in an AArch64 Linux with antt on the path (or ANTT), gcc, as, ld, python3 and the kernel's headers,
# with a kernel that has the vDSO, after x86-64's model is in build/x86-model. It does these things:
#   1. generates the model (`model/a64-linux/generate.py`);
#   2. compares its constants, layouts and numbers of system calls with the headers (`abi.py`);
#   3. checks the frame of a signal handler, the faults, what a system call keeps, the registers at
#      `execve`, the address space, the vDSO and the numbers of no call against the running kernel,
#      and the call tables of the runtime and of stage 0 against the model's numbers (`live.py`).
# Whether the model checks is `model/a64-linux/check.sh`'s business.
#
# Under a seccomp filter, as docker's default one, the calls of no number answer EPERM, and that they
# fail with ENOSYS is not observed: live.py says so in a note.

set -euo pipefail
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "error: this needs AArch64 Linux" >&2; exit 2; }

here=$(cd "$(dirname "$0")" && pwd)
model=$(cd "$here/../../a64-linux" && pwd)
work=$(mktemp -d "${CHECK_DIR:-/tmp}/abi.XXXXXX")
trap '[ -n "${KEEP:-}" ] || rm -rf "$work"' EXIT

python3 "$model/generate.py" "$work/model"
rc=0
python3 "$model/abi.py" "$work/model/user/src/Abi" || rc=1
gcc -O1 -o "$work/live" "$here/live.c"
for s in entry svc; do
  "${AS:-as}" "$here/$s.s" -o "$work/$s.o"
  "${LD:-ld}" -static -o "$work/$s" "$work/$s.o"
done
python3 "$here/live.py" "$work" || rc=1
exit $rc
