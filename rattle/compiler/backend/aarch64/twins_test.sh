#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# twins_test.sh LISTED OVERLAY: fails if the twins that twins.bzl lists are not those that `overlay` has,
# each with its twin, and one that is off by default with a `#` before it.
set -eu
sort "$1" > "$TEST_TMPDIR/listed"
grep -E '^#?compiler/' "$2" | sort > "$TEST_TMPDIR/overlay"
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
# `a64_` crates and `virtual_theory` have no crate of x86-64 to clash with.
missing=$(sed -n 's|^@*//compiler/backend/aarch64/proofs/.*:\([^.]*\).*$|\1|p' "$6" | grep -v -e '^a64_' -e '^virtual_theory$' | sort -u |
  grep -vxF -f "$5" || true)
[ -z "$missing" ] || {
  echo "crates of aarch64/proofs without a row in twins.bzl: $missing" >&2
  exit 1
}
