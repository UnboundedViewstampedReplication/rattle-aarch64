#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""What a proof target takes, read from the BUILD files without Bazel.

  python3 -B arm64-evidence/build_reader.py LABEL [--define NAME=VALUE]... [--list crates|libraries]

Follows the crate graph under LABEL with the twins and settings that the defines select on an
AArch64 Linux platform, and the AnTT libraries of each crate's logic. A rule that it doesn't know,
in a BUILD file that it reads, is an error. It doesn't say that Bazel reads the files the same way.
"""
import argparse
import glob
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1] / "rattle"
# The packages of a workspace that isn't Rattle's own are written //@main/...; `@rattle//...` there is Rattle's.
MAIN = "@main"
PLATFORM = {"@platforms//cpu:aarch64", "@platforms//os:linux"}
# Rules that a read BUILD file may call. Only LIBRARY_KINDS can stand under a crate.
KNOWN = """alias antt_library antt_own_library choice config_setting constraint_setting constraint_value
    crate_antt errors_test exports_files filegroup genrule imports_test joined_test logic logic_test
    package printing_test program_test rattle_binary rattle_exports rattle_join rattle_library
    rattle_logic rattle_test sh_test test_suite theorem_test verdict_test cc_library cc_binary
    rust_library rust_binary rust_test genquery kernel_replay_test realigned_test trusted_test proves_test
    with_sources_test all_sources stack_test printed_crate string_flag bool_flag""".split()


class Refused(Exception):
    pass


class Select:
    def __init__(self, parts):
        self.parts = parts  # lists or dicts of choices, joined with +

    def __add__(self, other):
        return Select(self.parts + (other.parts if isinstance(other, Select) else [other]))

    def __radd__(self, other):
        return Select([other] + self.parts)


class Struct:
    def __init__(self, **words):
        self.__dict__.update(words)


def label(text, package):
    mine = package == MAIN or package.startswith(MAIN + "/")
    if text.startswith("@rattle//"):
        text = text[len("@rattle"):]
    elif mine and text.startswith("//") and not text.startswith("//" + MAIN):
        text = "//" + MAIN + ("/" + text[2:] if text[2:] and text[2] != ":" else text[2:])
    if text.startswith(":"):
        return f"//{package}{text}"
    if text.startswith("@"):
        return text
    if not text.startswith("//"):
        return f"//{package}:{text}"
    return text if ":" in text else f"{text}:{text.rsplit('/', 1)[-1]}"


def package_of(target):
    return target[2:].split(":")[0]


class Reader:
    def __init__(self, defines, main=None):
        self.defines = defines
        self.main = main
        self.packages = {}

    def folder(self, package):
        if package == MAIN or package.startswith(MAIN + "/"):
            if not self.main:
                raise Refused(f"//{package}: no --workspace")
            return self.main / package[len(MAIN) + 1:]
        return ROOT / package

    def base(self, package):
        """The folder that the paths of a package's files are relative to."""
        return self.main if package.startswith(MAIN) else ROOT

    def glob(self, package, include, exclude=(), allow_empty=True):
        folder = self.folder(package)
        def matching(pattern):  # as Bazel, through folders that are links
            pattern = pattern + "/*" if pattern.endswith("**") else pattern
            return {folder / p for p in glob.glob(pattern, root_dir=folder, recursive=True)}

        found = set()
        for pattern in include:
            found |= {p for p in matching(pattern) if p.is_file()}
        for pattern in exclude:
            found -= matching(pattern)
        if package.startswith(MAIN):
            return sorted(f"{package}/{p.relative_to(folder)}" for p in found)
        return sorted(str(p.relative_to(ROOT)) for p in found)

    def package(self, package):
        if package in self.packages:
            return self.packages[package]
        build = self.folder(package) / "BUILD.bazel"
        if not build.is_file():
            raise Refused(f"//{package}: no BUILD.bazel")
        rules = self.packages[package] = {}

        def rule(kind):
            def declare(*args, **words):
                name = words.get("name", args[0] if args else None)
                if kind == "exports_files" or kind == "package":
                    return
                if name in rules:
                    raise Refused(f"//{package}:{name} is declared twice")
                rules[name] = (kind, words)
            return declare

        def unknown(name):
            def refuse(*args, **words):
                raise Refused(f"//{package}: unknown rule `{name}`")
            return refuse

        scope = {name: rule(name) for name in KNOWN}

        def load(source, *names, **renamed):
            for local, name in [(n, n) for n in names] + list(renamed.items()):
                if name == "TWINS":
                    scope[local] = self.twins
                elif name == "twin":
                    scope[local] = self.twin
                elif name in ("for_machine", "proofs_for_machine"):
                    scope[local] = getattr(self, name)
                elif name.isupper() or "_" in name and name.split("_")[0].isupper():
                    scope[local] = []
                elif name == "runfile":
                    scope[local] = lambda *a, **k: ""
                elif name in KNOWN:
                    scope[local] = rule(name)
                else:
                    scope[local] = unknown(name)

        def existing_rules():
            return {name: {"name": name, "kind": kind, **words} for name, (kind, words) in rules.items()}

        native = Struct(package_name=lambda: package, existing_rules=existing_rules,
                        package_relative_label=lambda text: label(text, package))
        scope.update(load=load, native=native, existing_rules=existing_rules, struct=Struct,
                     package_relative_label=native.package_relative_label,
                     select=lambda choices: Select([choices]),
                     glob=lambda include, **k: self.glob(package, include, **k))
        try:
            exec(compile(build.read_text(), str(build), "exec"), scope)
        except NameError as error:
            raise Refused(f"//{package}: unknown name: {error}") from None
        return rules

    def twins(self):
        raise Refused("TWINS is read as data")

    @property
    def twins(self):
        if not hasattr(self, "_twins"):
            scope = {"struct": Struct}
            path = ROOT / "compiler/backend/aarch64/twins.bzl"
            exec(compile(path.read_text(), str(path), "exec"), scope)
            self._twins = scope["TWINS"]
        return self._twins

    def twin(self, name):
        it = self.twins[name]
        base = "//compiler/backend/aarch64:"
        return Struct(label=it.label, setting=base + "use_" + getattr(it, "setting", name),
                      proof=getattr(it, "proof", None), proof_setting=base + "view_" + name)

    def for_machine(self, libraries):
        scope = {}
        path = ROOT / "compiler/backend/aarch64/logic.bzl"
        exec(compile(path.read_text(), str(path), "exec"), {"select": lambda c: c}, scope)
        copied = {}
        for key, name in libraries.items():
            copied[scope["_COPIES"].get(key, key)] = name
            if key in scope["_BESIDE"]:
                beside = scope["_BESIDE"][key]
                copied[beside[0]] = beside[1]
        return Select([{"//compiler/backend/aarch64:use_a64_logic": copied, "//conditions:default": libraries}])

    def proofs_for_machine(self, files, copied):
        return Select([{"//compiler/backend/aarch64:use_a64_logic": copied, "//conditions:default": files}])

    def find(self, target):
        rules = self.package(package_of(target))
        name = target.split(":")[1]
        return rules.get(name)

    def conditions(self, target):
        """A config_setting's requirements, or None if it doesn't match."""
        found = self.find(target)
        if not found or found[0] != "config_setting":
            raise Refused(f"{target}: not a config_setting")
        words, needs = found[1], set()
        unknown = set(words) - {"name", "constraint_values", "flag_values", "define_values", "visibility"}
        if unknown:
            raise Refused(f"{target}: unknown condition {sorted(unknown)}")
        for it in words.get("constraint_values", []):
            needs.add((label(it, package_of(target)), None))
        for flag, value in words.get("flag_values", {}).items():
            needs.add((label(flag, package_of(target)), value))
        for name, value in words.get("define_values", {}).items():
            needs.add(("define " + name, value))
        for key, value in needs:
            if value is None:
                holds = key in PLATFORM
            elif key.startswith("define "):
                holds = self.defines.get(key[7:]) == value
            else:
                kind, flag = self.find(key)
                if kind != "choice":
                    raise Refused(f"{key}: not a choice")
                given = self.defines.get(flag["name"], flag["values"][0])
                if given not in flag["values"]:
                    raise Refused(f"--define {flag['name']}={given} is unknown")
                holds = given == value
            if not holds:
                return None
        return needs

    def resolve(self, value, package):
        if not isinstance(value, Select):
            return value
        parts = []
        for part in value.parts:
            if not isinstance(part, dict):
                parts.append(part)
                continue
            matching = []
            for key, choice in part.items():
                if key != "//conditions:default":
                    needs = self.conditions(label(key, package))
                    if needs is not None:
                        matching.append((needs, choice))
            best = [c for n, c in matching if not any(n < other for other, _ in matching)]
            if len(best) > 1 and any(c != best[0] for c in best):
                raise Refused(f"//{package}: two settings match one select")
            if not best and "//conditions:default" not in part:
                raise Refused(f"//{package}: no setting matches a select")
            parts.append(best[0] if best else part["//conditions:default"])
        if len(parts) == 1:
            return parts[0]
        return [item for part in parts for item in part]

    def crate(self, target):
        """(label after the twin, options, dependency labels, files of srcs, specs, proofs, logic)."""
        found = self.find(target)
        if not found or found[0] not in ("rattle_library", "rattle_binary", "printed_crate"):
            raise Refused(f"{target}: not a crate that this reads ({found and found[0]})")
        kind, words = found
        package = package_of(target)
        if words.get("twin") is not None:
            twin = words["twin"]
            if twin.proof and self.conditions(twin.proof_setting) is not None:
                return self.crate(label(twin.proof, package))
            if self.conditions(twin.setting) is not None:
                return self.crate(label(twin.label, package))
        deps = list(self.resolve(words.get("deps", []), package))
        if words.get("uses_core", True):
            deps.insert(0, "@rattle//library/core")
        if kind == "printed_crate":  # its source is printed from an AnTT definition
            words = {**words, "srcs": [], "proves_on_build": False}
        files = {}
        defaults = {"srcs": ["src/**"], "specs": ["specs/**/*.antt", "lemmas/**/*.antt"],
                    "proofs": ["proofs/**/*.antt"]}
        declared = {}
        for key, patterns in defaults.items():
            given = words.get(key)
            if given is None:
                files[key] = self.glob(package, patterns)
                declared[key] = [self.file_label(f, package) for f in files[key]]
            else:
                given = self.resolve(given, package)
                files[key] = self.files(given, package)
                # A glob gives paths from the workspace's folder; what a BUILD file names is relative to its package.
                declared[key] = [self.file_label(f, package) if package and f.startswith(package + "/")
                                 else label(f, package) for f in given]
        logic = self.resolve(words.get("logic", "@rattle//bazel:checked_logic"), package)
        options = {k: self.resolve(v, package) for k, v in words.items()
                   if k not in ("name", "deps", "srcs", "specs", "proofs", "logic", "twin", "visibility", "tags")}
        options.setdefault("proves_on_build", True)
        if kind == "printed_crate":  # the genrule that prints it
            declared["srcs"] = [f"{target}_source"]
        return Struct(label=target, kind=kind, options=options, logic=label(logic, package),
                      deps=[label(d, package) for d in deps], declared=declared, **files)

    def file_label(self, path, package):
        return f"//{package}:{path[len(package) + 1 if package else 0:]}"

    def external(self, target):
        """The files of the two repositories that MODULE.bazel makes, as their rules put them together."""
        model = ROOT.parent / "x86-model"
        if target in ("@x86_model//x86:x86", "@x86_model//x86-user:x86-user"):
            name, folder = ("x86", "X86") if target.endswith(":x86") else ("x86-user", "X86User")
            return sorted(model.glob(f"{name}/antt/{folder}/**/*.antt"))
        if target.startswith("@call_table//"):
            return [target]  # MODULE.bazel makes it from lock files: named here, not made
        part = target.removeprefix("@a64_linux_model//:")
        here = ROOT / "compiler/backend/aarch64/model/a64-linux"
        refinement, proofs = ROOT / "compiler/backend/refinement", ROOT / "compiler/backend/aarch64/proofs/refinement"
        found = {}

        def add(folder, sub=""):
            found.update({str(p.relative_to(folder)): p for p in sorted(folder.glob(sub + "**/*.antt"))})

        kept = [line.partition("/") for line in (here / "kept.txt").read_text().split("\n")
                if line and not line.startswith("#")]
        if part in ("chip", "user"):
            library, inside = ("x86", "x86/antt/X86") if part == "chip" else ("x86-user", "x86-user/antt/X86User")
            found = {rel: model / inside / rel for of, _, rel in kept if of == library}
            if part == "chip":
                add(here / "chip")
        elif part == "words":
            add(refinement / "model/words/src")
            for left in ("Proofs/Addresses.antt", "Proofs/Sizes.antt", "Proofs/Widths.antt"):
                found.pop(left, None)
        elif part == "process":
            add(refinement / "model/process/src")
            add(proofs / "process")
        elif part in ("processor", "linux"):
            theirs = "x86" if part == "processor" else "linux"
            for folder in (refinement / theirs, proofs / theirs):
                for sub in ("specs/", "lemmas/", "proofs/"):
                    add(folder, sub)
        else:
            raise Refused(f"{target}: unknown external target")
        missing = [str(p) for p in found.values() if not p.is_file()]
        if missing:
            raise Refused(f"{target}: missing {missing[0]}")
        return sorted(found.values())

    def files(self, entries, package):
        found = []
        for entry in entries:
            at = label(entry, package)
            if at.startswith("@"):
                found += [str(p) for p in self.external(at)]
                continue
            rule = self.find(at)
            if not rule and at.endswith("_files") and self.find(at.removesuffix("_files")):
                inner = package_of(at)  # rattle_library's own filegroup
                found += self.glob(inner, ["BUILD.bazel", "src/**", "specs/**", "lemmas/**", "proofs/**"])
            elif (ROOT / entry).is_file():
                found.append(entry)
            elif (ROOT / package / entry).is_file():
                found.append(f"{package}/{entry}")
            elif not rule and (self.folder(package_of(at)) / at.split(":")[1]).is_file():
                found.append(f"{package_of(at)}/{at.split(':')[1]}")  # a file of another package
            elif rule and rule[0] == "genrule":
                found.append(at)  # a file that a command makes: named here, not made
            elif rule and rule[0] == "filegroup":
                found += self.files(self.resolve(rule[1].get("srcs", []), package_of(at)), package_of(at))
            elif rule and rule[0] == "crate_antt":
                words, inner = rule[1], package_of(at)
                for layer in words.get("layers", []):
                    found += self.files([label(layer, inner)], inner)
            else:
                raise Refused(f"//{package}: `{entry}` is no file, filegroup or crate_antt")
        return found

    def graph(self, target):
        found = self.find(target)
        if not found:
            raise Refused(f"{target}: not declared")
        if found[0] == "theorem_test":
            target = label(found[1]["crate"], package_of(target))
        crates, order, todo, names = {}, [], [target], {}
        while todo:
            at = todo.pop()
            if at in names:
                continue
            it = self.crate(at)
            names[at] = it.label
            if it.label not in crates:
                crates[it.label] = it
                todo += it.deps
        return names[target], crates, names

    def libraries(self, logics):
        """The AnTT libraries under some rattle_logic targets: label -> (folder, source files)."""
        found, todo, seen = {}, [], set()
        logics = list(logics)
        while logics:
            at = logics.pop()
            if at in seen or at.startswith("//bazel:checked"):
                continue
            seen.add(at)
            kind, words = self.find(at) or (None, None)
            if kind != "rattle_logic":
                raise Refused(f"{at}: not a rattle_logic")
            todo += [label(t, package_of(at)) for t in self.resolve(words["libraries"], package_of(at))]
            if words.get("base"):
                logics.append(label(words["base"], package_of(at)))
        while todo:
            at = todo.pop()
            if at in found or at == "//antt" or at.startswith("//bazel:"):
                continue
            if at.startswith("@"):
                found[at] = (at, [str(p) for p in self.external(at)])
                continue
            kind, words = self.find(at) or (None, None)
            package = package_of(at)
            if kind == "alias":
                todo.append(words["actual"])
                found[at] = (package, [])
                continue
            if kind == "antt_library":
                folder = package
            elif kind == "antt_own_library":
                folder = f"{package}/{words['folder']}"
            else:
                raise Refused(f"{at}: not an AnTT library ({kind})")
            found[at] = (folder, self.glob(folder, ["src/**/*.antt"]))
            todo += [label(t, package) for t in self.resolve(words.get("deps", []), package)]
        return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target")
    parser.add_argument("--define", action="append", default=[])
    parser.add_argument("--list", choices=["crates", "libraries"])
    parser.add_argument("--workspace", help="another Bazel module that uses Rattle's rules; LABEL is one of its targets")
    args = parser.parse_args()
    main_folder = Path(args.workspace).resolve() if args.workspace else None
    target = label(args.target, MAIN) if args.workspace else args.target
    reader = Reader(dict(d.split("=", 1) for d in args.define), main_folder)
    try:
        root, crates, _ = reader.graph(target)
        libraries = reader.libraries({it.logic for it in crates.values()})
    except Refused as error:
        sys.exit(f"refused: {error}")
    if args.list == "crates":
        for name in sorted(crates):
            print(name)
    elif args.list == "libraries":
        for name in sorted(libraries):
            print(name)
    else:
        print(f"{root}: {len(crates)} crates, {len(libraries)} AnTT libraries")


if __name__ == "__main__":
    main()
