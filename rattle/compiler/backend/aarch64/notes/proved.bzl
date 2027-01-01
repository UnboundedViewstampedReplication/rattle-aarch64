# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The built files of a proved library, for a test that proves programs on it."""

load("//bazel:proofs.bzl", "ProofInfo")
load("//bazel:rules.bzl", "CrateInfo")

def _proved_files_impl(ctx):
    crate, proof = ctx.attr.crate[CrateInfo], ctx.attr.crate[ProofInfo]
    lists = {
        "interfaces": [file for name, file in crate.named_interfaces.to_list() if name in ["core", ctx.attr.crate.label.name]],
        "contracts": [it.contracts for it in proof.library.values()],
        "theorems": proof.theorems.to_list(),
    }
    files = [it.passed_on for it in proof.library.values()]
    for kind, listed in lists.items():
        out = ctx.actions.declare_file("%s.%s" % (ctx.label.name, kind))
        ctx.actions.write(out, "".join([file.short_path + "\n" for file in listed]))
        files += [out] + listed
    return [DefaultInfo(files = depset(files))]

proved_files = rule(
    doc = "NAME.interfaces, NAME.contracts and NAME.theorems list what a program's steps read, theorems in link order.",
    implementation = _proved_files_impl,
    attrs = {"crate": attr.label(providers = [CrateInfo, ProofInfo])},
)
