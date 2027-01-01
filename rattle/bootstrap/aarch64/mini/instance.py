#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# instance.py LISTING PROGRAM: for a program other than cat, the line that final.py reads the limits, the crates,
# `main` and the claim from, taken from antt-core's print of that program's `Program.theorem`. Untrusted: the
# checker refuses a term whose arguments aren't the theorem's.
import re, sys
s = next(l for l in open(sys.argv[1]) if l.startswith(('sealed "Program.theorem"', '"Program.theorem"')))
crates = re.findall(r'"(Quoted-[^"]*\.code)"', s)
nats = [int(''.join(reversed(m.split())), 16) for m in re.findall(r'\(lit nat \[([0-9a-f ]+)\]\)', s)] or \
    [int(x) for x in re.findall(r'\\nat (\d+)', s)]
depth, main = nats[0], nats[-1]
code = '"RattleGuarantees.Crates.CrateCode"'
crate_list = '"RattleGenerated.Terms.nil" {0} %s' % code
for c in reversed(crates):
    crate_list = '"RattleGenerated.Terms.cons" {0} %s "%s" (%s)' % (code, c, crate_list)
claim = '("Rattle-%s-contracts.main-guarantee" {0} ("RattleSpecs.ThisTarget.targeting" "RattleLanguage.Target.aarch64"))' % sys.argv[2]
args = r'(record { max_type_depth = (\nat %d) }) (%s) (\nat %d) %s' % (depth, crate_list, main, claim)
print('"Instance.theorem" = "Rattle-a64_cat-specs.Cat.meets_when_built" %s (record {}) ("Program.theorem" {0})' % args)
