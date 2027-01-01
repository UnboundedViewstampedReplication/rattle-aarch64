# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The model of an AArch64 Linux process: x86-64's with this folder's files and patches.

It is what generate.py writes: kept.txt lists the modules taken from x86-64's model, chip/ has the
files that stand in their places or beside them, and user/ has the patches to x86-user. The
repository has the filegroups `chip` (library X86) and `user` (library X86User).
"""

load("//logic/linux/table:model.bzl", "copy_model")

# The folder of x86-64's model that each list in kept.txt is under.
_THEIRS = {
    "x86": "locked/x86/antt/X86/",
    "x86-user": "locked/x86-user/antt/X86User/",
}

# Modules of x86-64's words library that speak of its registers or instructions, which nothing here needs.
_WORDS_LEFT_OUT = ["Proofs/Addresses.antt", "Proofs/Sizes.antt", "Proofs/Widths.antt"]

def _files(folder):
    """Each file below a folder, by its path from the folder."""
    out = {}
    pending = [("", folder)]

    # Starlark has no recursion or `while`: more rounds than any tree here has entries.
    for _ in range(10000):
        if not pending:
            return out
        under, directory = pending.pop()
        for entry in directory.readdir():
            if entry.is_dir:
                pending.append((under + entry.basename + "/", entry))
            else:
                out[under + entry.basename] = entry
    fail("%s has too many folders" % folder)

def _named(line, rel, modules):
    """Whether a `pub mod` line of the file at `rel` names a module that is taken, or is no such line."""
    if not line.startswith("pub mod "):
        return True
    words = line[len("pub mod "):].strip().split(" ")
    if len(words) != 1:
        return True
    parts = rel.removesuffix(".antt").split("/")
    if parts[-1] == "Lib":
        parts = parts[:-1]
    name = "/".join(parts + words)
    for module in modules:
        if module == name or module.startswith(name + "/"):
            return True
    return False

def _write(rctx, files, into):
    """Writes each of `files`, without the lines that name a module that is not among them."""
    modules = [rel.removesuffix(".antt") for rel in files]
    for rel, file in files.items():
        lines = rctx.read(file).split("\n")
        rctx.file(into + rel, "\n".join([line for line in lines if _named(line, rel, modules)]), executable = False)

def _overlay(rctx, theirs, own, into, parts):
    """Puts x86-64's files with AArch64's in their places, and applies the patches.

    Args:
      rctx: the repository's context.
      theirs: x86-64's folder, or None.
      own: AArch64's folders: a later one's file stands in place of an earlier one's.
      into: where the files go.
      parts: the folders of each to take.
    """
    files = {}
    patches = {}
    for folder in ([theirs] if theirs else []) + own:
        rctx.watch_tree(folder)
        for part in parts:
            top = folder.get_child(part) if part else folder
            if not top.exists:
                continue
            for name, file in _files(top).items():
                rel = part + "/" + name if part else name
                if rel.endswith(".antt"):
                    files[rel] = file
                elif rel.endswith(".antt.patch"):
                    patches[rel.removesuffix(".patch")] = file
    for rel, file in files.items():
        rctx.file(into + rel, rctx.read(file), executable = False)

    for rel, file in patches.items():
        # A patch is for the file at its own path, whatever its header says.
        lines = rctx.read(file).split("\n")
        for at, line in enumerate(lines):
            if line.startswith("--- ") and at + 1 < len(lines) and lines[at + 1].startswith("+++ "):
                lines[at] = "--- " + into + rel
                lines[at + 1] = "+++ " + into + rel
        rctx.file("patch", "\n".join(lines), executable = False)
        rctx.patch("patch")
        rctx.delete("patch")

def _folder(rctx, label):
    return rctx.path(label).dirname

def _a64_linux_model_impl(rctx):
    copy_model(rctx, Label("//compiler/backend/refinement/model/source:model.lock"), is_whole = True)
    here = _folder(rctx, Label(":a64_linux.bzl"))
    backend = here.dirname.dirname.dirname
    proofs = backend.get_child("aarch64", "proofs", "refinement")

    rctx.watch(Label(":kept.txt"))
    taken = {library: {} for library in _THEIRS}
    for line in rctx.read(Label(":kept.txt")).split("\n"):
        if line and not line.startswith("#"):
            library, _, rel = line.partition("/")
            taken[library][rel] = rctx.path(_THEIRS[library] + rel)

    rctx.watch_tree(here.get_child("chip"))
    chip = dict(taken["x86"])
    chip.update({rel: file for rel, file in _files(here.get_child("chip")).items() if rel.endswith(".antt")})
    _write(rctx, chip, "chip/src/")

    # x86-user's text, without the lines that name what is left out, and then the patches to it.
    _write(rctx, taken["x86-user"], "user/src/")
    _overlay(rctx, None, [here.get_child("user")], "user/src/", [""])

    # The libraries over the two that rest on x86-64's model: as they are, or with files and patches
    # of aarch64/proofs/refinement.
    refinement = backend.get_child("refinement")
    words = refinement.get_child("model", "words", "src")
    rctx.watch_tree(words)
    _write(rctx, {rel: file for rel, file in _files(words).items() if rel.endswith(".antt") and rel not in _WORDS_LEFT_OUT}, "words/src/")
    _overlay(rctx, refinement.get_child("model", "process", "src"), [proofs.get_child("process")], "process/src/", [""])
    folders = ["specs", "lemmas", "proofs"]
    _overlay(rctx, refinement.get_child("x86"), [proofs.get_child("x86")], "processor/", folders)
    _overlay(rctx, refinement.get_child("linux"), [proofs.get_child("linux")], "linux/", folders)

    listed = "linux/specs/Lib.antt"
    rctx.file(listed, rctx.read(listed) + "pub mod CallNumbers\npub mod ReadBack\n", executable = False)

    rctx.delete("locked")
    rctx.file("BUILD.bazel", "".join([
        'filegroup(name = "%s", srcs = glob(["%s/**/*.antt"]), visibility = ["//visibility:public"])\n' % (it, it)
        for it in ["chip", "user", "words", "process", "processor", "linux"]
    ]), executable = False)

a64_linux_model = repository_rule(implementation = _a64_linux_model_impl)
