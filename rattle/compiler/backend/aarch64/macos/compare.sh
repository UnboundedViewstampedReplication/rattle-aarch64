#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# compare.sh ELF MACOFY [CONTAINER]: on a Mac. ELF and MACOFY are paths in a running Linux container
# (default `rattle`): an AArch64 executable that reads its input, and tool.rt as built. The Mac file
# made of ELF must give the same bytes and status as ELF gives on Linux, on 20 inputs. Then a planted
# fault (the shim loses the last byte of each write) must be caught.
#
# No theorem covers the Mac file. Trusted to make and run it: macos.rt, shim.c, gate.s, Apple's
# assembler, linker and ad-hoc signature, dyld, libSystem with libpthread's layout of thread slots
# (TPIDRRO_EL0), XNU, and that x16 and x17 hold nothing at any `svc`.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); elf=$1 tool=$2 box=${3:-rattle}
w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
docker exec -i "$box" sh -c "$tool < $elf" > "$w/image.s"
"$here/link.sh" "$w/image.s" "$w/mac"
PLANT=1 "$here/link.sh" "$w/image.s" "$w/planted"
sizes="0 1 2 3 15 16 17 255 4095 4096 4097 16383 16384 16385 65535 65536 65537 1000003 5000000"
i=10
for n in $sizes; do : > "$w/in$i"; [ $n = 0 ] || head -c $n /dev/urandom > "$w/in$i"; i=$((i + 1)); done
awk 'BEGIN { for (i = 0; i < 1000; i++) printf "text\n%c%clines\n", 0, 0 }' > "$w/in$i"
same=0 caught=0 inputs=0
for input in "$w"/in*; do
    inputs=$((inputs + 1))
    l=0; docker exec -i "$box" "$elf" < "$input" > "$w/linux" || l=$?
    m=0; "$w/mac" < "$input" > "$w/out" || m=$?
    if [ $l = $m ] && cmp -s "$w/linux" "$w/out"; then same=$((same + 1)); else echo "$(basename "$input") differs: status $l and $m"; fi
    p=0; "$w/planted" < "$input" > "$w/out" || p=$?
    [ $l = $p ] && cmp -s "$w/linux" "$w/out" || caught=$((caught + 1))
done
echo "no theorem covers the Mac file; trusted: the list in compare.sh"
echo "$(basename "$elf"): $same/$inputs the same as on Linux; planted fault caught on $caught/$inputs"
[ $same = $inputs ] && [ $caught -gt 0 ]
