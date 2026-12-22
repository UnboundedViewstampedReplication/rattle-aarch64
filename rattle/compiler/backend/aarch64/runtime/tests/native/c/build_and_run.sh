#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Builds the C tests with the generated routines, and runs them. See ../run.sh.
set -uo pipefail
cd "$(dirname "$0")"

cc="gcc -O1 -g -march=armv8.1-a"
freestanding="-nostdlib -static -ffreestanding -fno-stack-protector"
status=0

# Expects an exit status.
expect() {
  local want=$1
  shift
  "$@"
  local got=$?
  [ "$got" = "$want" ] || { echo "failed: $* gave status $got, not $want"; status=1; }
}

echo "== nothing lies below sp: AArch64 Linux has no red zone, so a signal's frame would overwrite it (the test helpers, rt_t_*, are left out)"
as -o red_zone.o linux/all.s && objdump -d --no-show-raw-insn red_zone.o > red_zone.dis
if awk '/^[0-9a-f]+ <.*>:/ {f = $2} f !~ /^<rt_t_/ && (/\[sp, #-[0-9]+\]($|[^!])/ || /sub[ \t]+x[0-9]+, sp, /) {print f, $0; bad = 1} END {exit !bad}' red_zone.dis; then
  echo "failed: a routine reads or writes below sp"; status=1
else
  echo "ok"
fi

echo "== the calls: stat, open, epoll, getdents, times, files, pages, futexes"
$cc -o tests_a tests_a.c tramp.s defs_a.s linux/all.s && expect 0 ./tests_a || status=1

echo "== the start: stack, pointers, vDSO clock, threads, SIGPIPE"
$cc $freestanding -Wl,-e,rt_start -o tests_b tests_b.c tramp.s defs_b.s linux/all.s &&
  expect 42 ./tests_b one two || status=1
expect 132 ./tests_b panic two > /dev/null 2>&1
expect 133 ./tests_b overflow two > /dev/null 2>&1

echo "== the start of a program that libc started"
$cc -o tests_c tests_c.c defs_c.s libc/all.s && expect 9 ./tests_c alpha "beta gamma" delta || status=1

echo "== the shared part of the start of a library"
$cc -o tests_d tests_d.c tramp_lib.s defs_a.s linux/all.s && expect 0 ./tests_d || status=1

echo "== the helpers: constants, additions, comparisons, far loads and stores"
$cc -o tests_e tests_e.c tramp.s defs_a.s linux/all.s && expect 0 ./tests_e || status=1

echo "== the vDSO lookup, with a library that is missing or wrong"
$cc -o tests_f tests_f.c defs_f.s linux/all.s && expect 0 ./tests_f || status=1

[ "$status" = 0 ] && echo "all passed" || echo "FAILED"
exit $status
