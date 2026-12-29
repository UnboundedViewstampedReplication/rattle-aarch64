#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# twins_test.sh LISTED OVERLAY: fails if the twins that twins.bzl lists are not those that `overlay` has,
# each with its twin, and one that is off by default with a `#` before it.
set -eu
sort "$1" > "$TEST_TMPDIR/listed"
grep -E '^#?(compiler|tools)/' "$2" | sort > "$TEST_TMPDIR/overlay"
diff -u "$TEST_TMPDIR/overlay" "$TEST_TMPDIR/listed" || {
  echo "twins.bzl and overlay differ: change them together" >&2
  exit 1
}

# LISTED_PROVED CRATES: the proved crates that twins.bzl names are the crates of their theorem_tests.
sort "$3" > "$TEST_TMPDIR/named"
sed 's/^@@*//' "$4" | sort > "$TEST_TMPDIR/tested"
diff -u "$TEST_TMPDIR/named" "$TEST_TMPDIR/tested" || {
  echo "a proof label in twins.bzl is not the crate of its theorem_test" >&2
  exit 1
}

# ROW_NAMES CLOSURE: a crate of aarch64/proofs that no row names would sit beside x86-64's crate of its name. The
# `a64_` crates, `virtual_theory` and `flat_join` have no crate of x86-64 to clash with.
missing=$(sed -n 's|^@*//compiler/backend/aarch64/proofs/.*:\([^.]*\).*$|\1|p' "$6" | grep -v -e '^a64_' -e '^virtual_theory$' -e '^flat_join$' | sort -u |
  grep -vxF -f "$5" || true)
[ -z "$missing" ] || {
  echo "crates of aarch64/proofs without a row in twins.bzl: $missing" >&2
  exit 1
}

# OVER_OPEN: no test that counts stands on a crate that is_open.
[ ! -s "$7" ] || {
  echo "tests that count and rest on an open proof (mark their rows is_open in twins.bzl):" >&2
  cat "$7" >&2
  exit 1
}

# SUITE_LISTED SUITE_TESTS: every target that a test_suite of this package names is a test.
sort "$8" > "$TEST_TMPDIR/in_suites"
sed 's/^@@*//' "$9" | sort > "$TEST_TMPDIR/are_tests"
diff -u "$TEST_TMPDIR/in_suites" "$TEST_TMPDIR/are_tests" || {
  echo "a test_suite names a target that is no test (the lines with -)" >&2
  exit 1
}

# IN_NO_SUITE: the theorem_test of each row's proof is in a suite.
[ ! -s "${10}" ] || {
  echo "proofs that twins.bzl names and :proved doesn't run: $(cat "${10}")" >&2
  exit 1
}

# Then pairs of an AArch64 copy and its .diff: the copy is x86-64's file, at the same path without
# `aarch64/`, but for the lines in the diff, so a change of x86-64's file that the copy doesn't take
# shows here. Sorted, since two versions of diff may pair equal lines differently.
shift 10
while [ $# -ge 2 ]; do
  copy=$1
  listed=$2
  shift 2
  shared=$(printf '%s\n' "$copy" | sed -e 's#backend/aarch64/verified/#cli/verified/#' -e 's#backend/aarch64/#backend/#')
  sort "$listed" > "$TEST_TMPDIR/listed"
  diff "$shared" "$copy" | grep '^[<>]' | sort | diff -u "$TEST_TMPDIR/listed" - || {
    echo "$copy differs from $shared in other lines than $listed lists" >&2
    exit 1
  }
done
