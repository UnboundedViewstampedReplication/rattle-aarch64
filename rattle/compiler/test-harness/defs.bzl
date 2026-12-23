# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified for the independent Linux AArch64 port by parasxos, 2026-12-22.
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

def _expected(a64_quick_stdout):
    if not a64_quick_stdout:
        return ["$(rootpath stdout)"]
    return select({
        "//compiler/backend/aarch64:use_quick": ["$(rootpath %s)" % a64_quick_stdout],
        "//conditions:default": ["$(rootpath stdout)"],
    })

def printing_test(name, arguments = [], in_source = False, a64_quick_stdout = None, **kwargs):
    """Builds the program NAME. NAME_test checks that, given `arguments`, it prints the package's file stdout.

    With in_source it runs in the package's folder, and may read any source. So its result isn't cached.
    Where the quick generator is AArch64's twin, it prints the file a64_quick_stdout instead, if there is one.
    """
    rattle_binary(name = name, **kwargs)
    sh_test(
        name = name + "_test",
        size = "large",
        srcs = ["//compiler/test-harness:compare.sh"],
        args = ["$(rootpath %s)" % name] + _expected(a64_quick_stdout) +
               ["in-source" if in_source else "here"] + arguments,
        data = [name, "stdout"] + ([a64_quick_stdout] if a64_quick_stdout else []),
        tags = ["runs_program"] + (["external"] if in_source else []),
    )
