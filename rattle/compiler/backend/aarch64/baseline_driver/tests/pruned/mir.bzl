"""The file of MIR of a program with a verdict: its verdict's own command, with `--mir`."""

_MirInfo = provider(fields = ["file"])

def _aspect_impl(target, ctx):
    found = [it for it in target.actions if it.argv and "verdict" in it.argv and "--output" in it.argv]
    if len(found) != 1:
        fail("%s has %d verdict actions" % (target.label, len(found)))
    words = list(found[0].argv)
    mir = ctx.actions.declare_file(target.label.name + ".mir")
    at = words.index("--output") + 1
    words[at] = mir.path
    words.insert(words.index("verdict") + 1, "--mir")
    ctx.actions.run_shell(
        command = '"$@"',
        arguments = words,
        inputs = found[0].inputs,
        outputs = [mir],
        mnemonic = "RattleMir",
    )
    return [_MirInfo(file = mir)]

_mir_of = aspect(implementation = _aspect_impl)

def _impl(ctx):
    return [DefaultInfo(files = depset([ctx.attr.program[_MirInfo].file]))]

mir_file = rule(
    implementation = _impl,
    attrs = {"program": attr.label(aspects = [_mir_of])},
)
