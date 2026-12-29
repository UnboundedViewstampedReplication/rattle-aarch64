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

# SHARED COPY DIFF: arm64's compare.rt is x86-64's but for the lines in compare.diff, so a change of
# x86-64's file that the copy doesn't take shows here. Sorted, since two versions of diff may pair equal
# lines differently.
sort "${13}" > "$TEST_TMPDIR/listed"
diff "${11}" "${12}" | grep '^[<>]' | sort | diff -u "$TEST_TMPDIR/listed" - || {
  echo "aarch64/codegen/src/compare.rt differs from codegen/src/compare.rt in other lines than compare.diff lists" >&2
  exit 1
}

# The same for linked.rt: args 14 and 15 are arm64's file and its diff, and x86-64's files follow.
linked="${14}"
listed="${15}"
shift 15
for file in "$@"; do
  case "$file" in */codegen/src/linked.rt) shared=$file ;; esac
done
sort "$listed" > "$TEST_TMPDIR/linked"
diff "${shared:?}" "$linked" | grep '^[<>]' | sort | diff -u "$TEST_TMPDIR/linked" - || {
  echo "aarch64/codegen/src/linked.rt differs from codegen/src/linked.rt in other lines than linked.diff lists" >&2
  exit 1
}
