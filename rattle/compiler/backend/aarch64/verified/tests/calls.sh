#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# A system call that the theorem leaves out is refused by name where `main` reaches it. In code that `main` doesn't
# reach it's dropped with that code, and the program is built and runs.
set -euo pipefail

CRATES={crates} PATHS={paths} PROGRAM={program}
program=$(realpath -s "$PROGRAM")
# The library's crates, out of the program's own list, and their sources.
mapfile -t std < <(grep '=library/' "$CRATES")
library=$(sed -n 's|=library/.*||p' "$CRATES" | paste -sd,)
grep '^library/' "$PATHS" > "$TEST_TMPDIR/paths"
tar c --format=ustar --dereference --hard-dereference -T "$TEST_TMPDIR/paths" > "$TEST_TMPDIR/library.tar"
cd "$TEST_TMPDIR"
tar xf library.tar

# compile NAME BODY...: NAME.elf from a program with this text, and the compiler's errors in NAME.log. Only `std`
# declares a system call, so the program calls `getpgrp` through `std`.
compile() {
    printf '%s\n' "${@:2}" > "$1.rt"
    tar c --format=ustar library "$1.rt" |
        "$program" mir --threads 8 --library-crates "$library" "${std[@]}" "$1=$1.rt,core,std" > "$1.mir"
    "$program" compile --threads 8 --unproved --baseline < "$1.mir" > "$1.elf" 2> "$1.log"
}

compile dead 'fn unused() { let _ = std::os::linux::getpgrp(); }' 'fn main() -> u8 { 0 }'
chmod +x dead.elf
./dead.elf

! compile reached 'fn main() -> u8 { let _ = std::os::linux::getpgrp(); 0 }'
grep -qF 'the theorem leaves out the system call `getpgrp`' reached.log
