# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""A test that checks one crate's theorem again with both of antt-core's kernels, from the terms that Bazel built."""

load("//bazel:logic.bzl", "LogicInfo")

_Terms = provider(
    doc = "The folders of checked terms of a target.",
    fields = {
        "contracts": "A depset of the contracts of it and of all the crates below it, each after those that it uses.",
        "logic": "A depset of the folders of the logic that it and the crates below it were checked in.",
        "own": "The folders of its own actions.",
    },
)

# In the order in which their terms are read.
_EDGES = ["twin", "_linux_logic", "logic", "base", "deps"]

def _terms_impl(target, ctx):
    # Its twin's providers are the target's, and nothing of its own is built (`_stand_in` in bazel/rules.bzl).
    twin = getattr(ctx.rule.attr, "twin", None)
    if twin and _Terms in twin:
        return [twin[_Terms]]

    below = []
    for name in _EDGES:
        value = getattr(ctx.rule.attr, name, None)
        for it in value if type(value) == "list" else [value]:
            if it != None and type(it) == "Target" and _Terms in it:
                below.append(it[_Terms])
    own = []
    for action in target.actions:
        own += [f for f in action.outputs.to_list() if f.is_directory and f.basename.endswith(".cache")]
    logic = [target[LogicInfo].checked] if LogicInfo in target and target[LogicInfo].checked else []
    return [_Terms(
        contracts = depset([f for f in own if f.basename.endswith(".contracts.cache")], transitive = [it.contracts for it in below], order = "postorder"),
        logic = depset(logic, transitive = [it.logic for it in below], order = "postorder"),
        own = own,
    )]

_terms = aspect(implementation = _terms_impl, attr_aspects = _EDGES)

def _replay_impl(ctx):
    terms = ctx.attr.crate[_Terms]
    own = {f.path: True for f in terms.own}
    folders = terms.logic.to_list() + [f for f in terms.contracts.to_list() if f.path not in own] + terms.own

    words = ctx.actions.args()
    words.set_param_file_format("multiline")
    words.add("--antt", ctx.executable._antt.short_path)
    words.add("--item", ctx.attr.item)
    words.add("--theorem", ctx.label.name)
    words.add("--target=%s" % ctx.attr.crate.label)  # a label starts with @, which would name a file
    words.add_all(ctx.attr.axioms, before_each = "--axiom")
    words.add_all(ctx.attr.excludes, before_each = "--excludes")
    words.add_all([f.short_path for f in folders], expand_directories = False)
    list_file = ctx.actions.declare_file(ctx.label.name + ".words")
    ctx.actions.write(list_file, words)

    script = ctx.actions.declare_file(ctx.label.name + ".sh")
    ctx.actions.write(script, "#!/bin/sh\nexec python3 -I %s @%s\n" % (ctx.file._script.short_path, list_file.short_path), is_executable = True)
    runfiles = ctx.runfiles([ctx.file._script, list_file] + folders).merge(ctx.attr._antt[DefaultInfo].default_runfiles)
    return [DefaultInfo(executable = script, runfiles = runfiles.merge(ctx.runfiles([ctx.executable._antt])))]

kernel_replay_test = rule(
    implementation = _replay_impl,
    test = True,
    attrs = {
        "axioms": attr.string_list(doc = "The axioms that the theorem may rest on."),
        "crate": attr.label(mandatory = True, aspects = [_terms]),
        "excludes": attr.string_list(doc = "What the theorem does not say."),
        "item": attr.string(mandatory = True, doc = "The theorem's name, as antt-core's --show takes it."),
        "_antt": attr.label(default = "@antt_src//:antt-core", executable = True, cfg = "target"),
        "_script": attr.label(default = "replay.py", allow_single_file = True),
    },
)
