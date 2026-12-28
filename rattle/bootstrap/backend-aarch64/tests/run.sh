#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# run.sh TEST_FOLDER...: builds each test program with the AArch64 stage-0 backend, runs it, and checks
# it as its `program_test` in BUILD.bazel says: the exit `status`, 0 if it names none, and the `output`
# file if it names one. Only programs that need just the standard library are built. Stage 0 wants a
# `main` that returns a `u8` or an `ExitCode`. In a copy of any other program, a new `main` gives what
# `Termination::report` makes of the old one's result, as the compiler does. Each takes about
# ten minutes, most of them for the standard library. Run it on an AArch64 Linux machine.

set -euo pipefail

rattle=$(cd "$(dirname "$0")/../../.." && pwd)
root=${WORK_ROOT:-$rattle/build/aarch64-tests}
failed=0

for test in "$@"; do
  test=$(cd "$test" && pwd)
  name=$(basename "$test")
  if ! grep -qE '^ *deps = \["//library/std"\],?$' "$test/BUILD.bazel"; then
    echo "skip $name: it needs more than the standard library"
    continue
  fi
  status=$(sed -nE 's/^ *status = ([0-9]+),?$/\1/p' "$test/BUILD.bazel")
  output=$(sed -nE 's/^ *output = "([^"]+)",?$/\1/p' "$test/BUILD.bazel")
  dir=$root/$name
  rm -rf "$dir"
  mkdir -p "$dir"
  cp -R "$test/src" "$dir/src"
  if grep -qE '^fn main\(\)' "$dir/src/main.rt" && ! grep -qE '^fn main\(\) -> (u8|(std::process::)?ExitCode)\b' "$dir/src/main.rt"; then
    sed -i -E 's/^fn main\(\)/fn main_of_the_test()/' "$dir/src/main.rt"
    printf '\nfn main() -> std::process::ExitCode {\n    std::process::Termination::report(main_of_the_test())\n}\n' >> "$dir/src/main.rt"
  fi
  cat > "$dir/crates" <<END
core $rattle/library/core/src/lib.rt
os $rattle/library/os/src/lib.rt
access $rattle/library/access/src/lib.rt os
heap $rattle/library/heap/src/lib.rt os
global $rattle/library/global/src/lib.rt
alloc $rattle/library/alloc/src/lib.rt global
std $rattle/library/std/src/lib.rt os access heap global alloc
app $dir/src/main.rt std
END
  if ! WORK=$dir/work RATTLE_BACKEND=aarch64 "$rattle/reference/stage0/stage0.sh" --unproved \
      "$dir/crates" "$dir/$name" > "$dir/build.log" 2>&1; then
    echo "FAIL $name: the build failed, see $dir/build.log"
    failed=1
    continue
  fi
  got=0
  "$dir/$name" > "$dir/output" 2>&1 || got=$?
  if [ "$got" != "${status:-0}" ]; then
    echo "FAIL $name: exit status $got, wanted ${status:-0}"
    failed=1
  elif [ "$output" ] && ! diff -q "$test/$output" "$dir/output" > /dev/null; then
    echo "FAIL $name: the output differs from $output"
    failed=1
  else
    echo "ok   $name"
  fi
done
exit $failed
