# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified for the independent Linux ARM64 port by parasxos, 2026-12-25.
"""Tests of the compiler's crates."""

load("@rules_shell//shell:sh_test.bzl", "sh_test")
load("//bazel:rules.bzl", "rattle_binary", "rattle_library")

def unit_tests(name, deps, cc_deps = None, **kwargs):
    """Builds the library NAME, whose tests src/main.rt lists. NAME_test runs them."""
    rattle_library(name = name, deps = deps, **kwargs)
    rattle_binary(
        name = name + "_main",
        cc_deps = cc_deps,
        deps = deps + [name, "//compiler/test-harness:test_harness"],
        **kwargs
    )
    sh_test(
        name = name + "_test",
        srcs = ["//compiler/test-harness:run.sh"],
        args = ["$(rootpath %s_main)" % name],
        data = [name + "_main"],
        tags = ["runs_program"],
    )

def _expected(a64_quick_stdout, a64_stdout):
    if not a64_quick_stdout and not a64_stdout:
        return ["$(rootpath stdout)"]
    files = {"//conditions:default": ["$(rootpath stdout)"]}
    if a64_stdout:
        files["@platforms//cpu:aarch64"] = ["$(rootpath %s)" % a64_stdout]
        files["//compiler/backend/aarch64:no_twins"] = ["$(rootpath stdout)"]
    if a64_quick_stdout:
        # More specific than the CPU alone, so with both files this one is taken.
        files["//compiler/backend/aarch64:use_quick"] = ["$(rootpath %s)" % a64_quick_stdout]
    return select(files)

def printing_test(name, arguments = [], in_source = False, a64_quick_stdout = None, a64_stdout = None, x86_only = None, **kwargs):
    """Builds the program NAME. NAME_test checks that, given `arguments`, it prints the package's file stdout.

    With in_source it runs in the package's folder, and may read any source. So its result isn't cached.
    Where the quick generator is AArch64's twin, it prints the file a64_quick_stdout instead, if there is one. On AArch64, a64_stdout is the file it prints
    under any generator that a64_quick_stdout does not cover. Where
    --define=a64_twins=none builds x86-64's generators on AArch64, it prints stdout.
    With x86_only, the name of a crate's AArch64 twin, the program tests what only x86-64's crate does, so it is
    incompatible where the twin stands in for that crate.
    """
    if x86_only:
        kwargs["target_compatible_with"] = select({
            "//compiler/backend/aarch64:use_" + x86_only: ["@platforms//:incompatible"],
            "//conditions:default": [],
        })
    rattle_binary(name = name, **kwargs)
    sh_test(
        name = name + "_test",
        size = "large",
        srcs = ["//compiler/test-harness:compare.sh"],
        args = ["$(rootpath %s)" % name] + _expected(a64_quick_stdout, a64_stdout) +
               ["in-source" if in_source else "here"] + arguments,
        data = [name, "stdout"] + ([a64_quick_stdout] if a64_quick_stdout else []) + ([a64_stdout] if a64_stdout else []),
        tags = ["runs_program"] + (["external"] if in_source else []),
    )
