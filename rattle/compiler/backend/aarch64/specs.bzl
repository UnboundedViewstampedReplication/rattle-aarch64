# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The specs/, lemmas/ and proofs/ of a crate, put together from other packages' files. BAZEL.md has the design."""

_FOLDERS = ["lemmas", "proofs", "specs", "src"]

def _from_folder(file):
    """A file's path from the first specs/, lemmas/, proofs/ or src/ in its path below its package."""
    package = file.owner.package + "/" if file.owner.package else ""
    parts = file.short_path.removeprefix(package).split("/")
    for index, part in enumerate(parts):
        if part in _FOLDERS:
            return parts[index:]
    fail("%s is in none of %s" % (file.short_path, _FOLDERS))

def _impl(ctx):
    files = {}
    for layer in ctx.attr.layers:
        for file in layer[DefaultInfo].files.to_list():
            if not file.basename.endswith(".antt"):
                continue
            parts = _from_folder(file)
            folder = ctx.attr.into if parts[0] == "src" else parts[0]
            if folder not in ctx.attr.folders or parts[1].removesuffix(".antt") in ctx.attr.without:
                continue
            files["/".join([folder] + parts[1:])] = file

    # A library's name is followed by a module's, as `A64.Base`; in a crate's specs that is `Rattle.NAME.specs.Base`.
    # A file that gives a module of its own that name, as `use Rattle.M as X86`, keeps it.
    renames = [
        (library, "s/(^|[^A-Za-z0-9_.])%s\\./\\1Rattle.%s.specs./g" % (library, crate))
        for library, crate in ctx.attr.rename.items()
    ]

    # `package.A64.` is that library too, as the overlay mounts it.
    mounted = [
        "s/(^|[^A-Za-z0-9_.])package\\.%s\\./\\1Rattle.%s.specs./g" % (library, crate)
        for library, crate in ctx.attr.rename.items()
    ]

    # A module that is left out goes from the list of its parent's too.
    removals = ["/^(pub )?mod %s *$/d" % module for module in ctx.attr.without]

    outputs = []
    for path, file in files.items():
        output = ctx.actions.declare_file(path)
        outputs.append(output)
        if renames or removals:
            script = ["file=$1; out=$2; set --"]
            script += [
                "grep -qE '^[[:space:]]*use [^ ]+ as %s[[:space:]]*$' \"$file\" || set -- \"$@\" -e '%s'" % rename
                for rename in renames
            ]
            script += ["set -- \"$@\" -e '%s'" % edit for edit in mounted + removals]
            ctx.actions.run_shell(
                command = "\n".join(script + ["sed -E -e '' \"$@\" \"$file\" > \"$out\""]),
                arguments = [file.path, output.path],
                inputs = [file],
                outputs = [output],
                mnemonic = "AnttRename",
            )
        else:
            ctx.actions.symlink(output = output, target_file = file)
    return [DefaultInfo(files = depset(outputs))]

crate_antt = rule(
    doc = "Writes the .antt files of `layers` below this package, which has to have none of its own at those paths.",
    implementation = _impl,
    attrs = {
        "folders": attr.string_list(doc = "Which of them this target gives.", default = ["specs", "lemmas"]),
        "into": attr.string(doc = "What a library's src/ becomes.", default = "specs"),
        "layers": attr.label_list(doc = "Files and filegroups. A later one's file stands in place of an earlier one's of the same path.", allow_files = True),
        "rename": attr.string_dict(doc = "Each library that the files import, with the crate whose specs it is here."),
        "without": attr.string_list(doc = "Modules to leave out, by their file's or folder's name at the top."),
    },
)
