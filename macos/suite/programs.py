# SPDX-License-Identifier: Apache-2.0
"""The programs of rattle/tests, read from its BUILD files.

The list is every `program_test` and `joined_test`, which are the targets that build a program,
run it and compare what it does. Nothing here needs Bazel: the files are evaluated as Python,
with stand-ins that record the declarations."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT / "rattle"
LIBRARIES = ("core", "os", "access", "global", "alloc", "heap", "std")


class Stand:
    """Whatever else a BUILD file names: callable, addable, and recorded nowhere."""

    def __call__(self, *a, **k):
        return self

    def __getattr__(self, name):
        return self

    def __add__(self, other):
        return other

    __radd__ = __add__

    def __iter__(self):
        return iter(())

    def __or__(self, other):
        return other


def evaluate(folder):
    """(programs, libraries) that one BUILD.bazel declares."""
    programs, libraries, generated = [], {}, {}
    package = folder.relative_to(REPO).as_posix()

    def genrule(outs=(), cmd="", **_):
        for out in outs:
            generated[out] = (list(outs), cmd)

    def program(kind):
        def declare(name, **fields):
            programs.append({"kind": kind, "label": f"{package}:{name}", "package": package,
                             "name": name, "generated": generated, **fields})
        return declare

    def library(name, deps=(), **fields):
        libraries[f"{package}:{name}"] = {"name": name, "package": package, "deps": list(deps),
                                          **fields}

    def glob(include, exclude=(), **_):
        left_out = {p for pattern in exclude for p in folder.glob(pattern)}
        return sorted({p.relative_to(folder).as_posix() for pattern in include
                       for p in folder.glob(pattern) if p.is_file() and p not in left_out})

    code = compile((folder / "BUILD.bazel").read_text(), str(folder / "BUILD.bazel"), "exec")
    names, todo = set(), [code]
    while todo:
        one = todo.pop()
        names.update(one.co_names)
        todo += [c for c in one.co_consts if hasattr(c, "co_names")]
    scope = {name: Stand() for name in names if not hasattr(__builtins__, name)
             and name not in __builtins__}
    scope.update(load=lambda *a, **k: None, glob=glob, select=lambda choices: choices.get(
        "//conditions:default", []), program_test=program("program"),
        joined_test=program("joined"), rattle_library=library, genrule=genrule,
        # The statuses of tests/defs.bzl for a program that dies of SIGILL and of SIGTRAP.
        PANICKED=132, OVERFLOWED=133)
    exec(code, scope)
    return programs, libraries


def declared():
    programs, libraries = [], {}
    for top in ("tests", "library"):
        for build in sorted((REPO / top).rglob("BUILD.bazel")):
            found, below = evaluate(build.parent)
            programs += found if top == "tests" else []
            libraries.update(below)
    return programs, libraries


def resolve(label, package):
    """`//a/b:c`, `//a/b`, `:c` or `c` as `a/b:c`."""
    label = str(label).removeprefix("@rattle")
    if label.startswith("//"):
        path, _, name = label[2:].partition(":")
        return f"{path}:{name or path.rsplit('/', 1)[-1]}"
    return f"{package}:{label.removeprefix(':')}"


def root_of(target, stem):
    if "root" in target:
        return f"{target['package']}/{str(target['root']).removeprefix(':')}"
    for suffix in (".rs", ".rt"):
        if (REPO / target["package"] / (stem + suffix)).is_file():
            return f"{target['package']}/{stem}{suffix}"
    raise ValueError(f"no root file in {target['package']}")


def crate_name(target):
    return target["name"].partition(".")[0]


def options(target, name):
    """The options that name a crate's conditions, as bazel/proofs.bzl gives them."""
    words = [w for feature in target.get("crate_features", [])
             for w in ("--feature", f"{name}/{feature}")]
    if not target.get("debug_assertions", True):
        words += ["--no-debug-assertions", name]
    if target.get("crate_edition"):
        words += ["--edition", f"{name}/{target['crate_edition']}"]
    return words


def manifest(program, libraries):
    """The crates of a program as (name, root, dependencies), its own last, the packages whose
    files it reads and the compiler's options for them."""
    lines, names, packages, words = [], {}, {program["package"]}, []
    own = crate_name(program)

    def visit(label):
        key = label.split(":")[0]
        if key.startswith("library/") and key.split("/")[1] in LIBRARIES and key.count("/") == 1:
            return key.split("/")[1]
        if label in names:
            return names[label]
        if label not in libraries:
            raise ValueError(f"unknown library {label}")
        library = libraries[label]
        if library.get("cc_deps") is not None or library.get("rust_deps") is not None:
            raise ValueError("calls C or Rust")
        deps = [visit(resolve(d, library["package"])) for d in library["deps"]]
        name = library["name"]
        if name in names.values() or name == own:
            raise ValueError(f"two crates named {name}")
        core = [] if library.get("uses_core") is False else ["core"]
        lines.append((name, root_of(library, "src/lib"), list(dict.fromkeys(core + deps))))
        packages.add(library["package"])
        words.extend(options(library, name))
        names[label] = name
        return name

    deps = [visit(resolve(d, program["package"])) for d in program.get("deps", [])]
    lines.append((own, root_of(program, "src/main"), list(dict.fromkeys(["core"] + deps))))
    return lines, packages, words + options(program, own)
