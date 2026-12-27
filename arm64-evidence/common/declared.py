# SPDX-License-Identifier: Apache-2.0
"""Read what the BUILD files say of the test programs, without Bazel.

A BUILD file is run as Python. The repository's own macros, such as `program_test`, run as they are written.
Bazel's rules and those of //bazel only record their arguments.
"""

import fnmatch
import os
from pathlib import Path
import re

# The five folders that Qubitpage's conformance.sh searches, and its test for a program.
FOLDERS = ("library", "first_programs", "language", "panic", "dialect")
MAIN = re.compile(rb"^(pub )?fn main", re.M)
STD = {"//library/core", "//library/std"}


class Opaque:
    """A Bazel value that no test's declaration depends on."""

    def __init__(self, name):
        self._name = name

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Opaque(f"{self._name}.{name}")

    def __call__(self, *args, **kwargs):
        return Opaque(self._name)

    def __or__(self, other):
        return self

    __ror__ = __add__ = __radd__ = __or__

    def __getitem__(self, key):
        return self

    def __iter__(self):
        return iter(())


class Recorded(Opaque):
    """A rule. A .bzl file that defines one names it later, by assigning it."""

    def __init__(self, files, name=None):
        super().__init__(name)
        self._files = files

    def __call__(self, *args, **kwargs):
        self._files.record(self._name, kwargs)
        return Opaque(self._name)


def matches(path, pattern):
    if not pattern:
        return not path
    if pattern[0] == "**":
        return any(matches(path[i:], pattern[1:]) for i in range(len(path) + 1))
    return bool(path) and fnmatch.fnmatchcase(path[0], pattern[0]) and matches(path[1:], pattern[1:])


class BuildFiles:
    """The packages of a `rattle` folder."""

    def __init__(self, root):
        self.root, self.modules, self.packages, self.package = Path(root), {}, {}, None

    def record(self, kind, arguments):
        if self.package in self.packages and arguments.get("name"):
            self.packages[self.package][arguments["name"]] = dict(arguments, kind=kind)

    def glob(self, include, exclude=(), **_):
        base, found = self.root / self.package, []
        for folder, below, files in os.walk(base):
            below[:] = [name for name in below if not Path(folder, name, "BUILD.bazel").exists()]
            for file in files:
                path = Path(folder, file).relative_to(base).as_posix()
                wanted, unwanted = ([matches(path.split("/"), it.split("/")) for it in its] for its in (include, exclude))
                if any(wanted) and not any(unwanted):
                    found.append(path)
        return sorted(found)

    def names(self):
        native = Opaque("native")
        native.glob = self.glob
        native.existing_rule = lambda name: self.packages[self.package].get(name)
        native.package_name = lambda: self.package
        env = {name: Opaque(name) for name in (
            "aspect", "attr", "depset", "provider", "repository_rule", "CcInfo", "DefaultInfo", "OutputGroupInfo",
            "config", "platform_common", "cc_common", "struct", "testing")}
        env.update({name: Recorded(self, name) for name in (
            "alias", "config_setting", "exports_files", "filegroup", "genrule", "package", "test_suite")})
        return env | {
            "native": native, "glob": self.glob, "package_name": lambda: self.package, "Label": str,
            "rule": lambda *args, **kwargs: Recorded(self),
            "select": lambda choices, **_: choices["//conditions:default"], "fail": self.fail,
        }

    @staticmethod
    def fail(*words, **_):
        raise ValueError(" ".join(map(str, words)))

    def run(self, path, env):
        def load(label, *symbols, **renamed):
            for new, old in (dict(zip(symbols, symbols)) | renamed).items():
                module = self.module(label)
                env[new] = Recorded(self, old) if module is None else module[old]

        env["load"] = load
        exec(compile((self.root / path).read_text(), str(path), "exec"), env)
        return env

    def module(self, label):
        """The names of a .bzl file, or None for one whose rules are only recorded."""
        if label.startswith(("@", "//bazel")):
            return None
        path = label.removeprefix("//").replace(":", "/") if label.startswith("//") else f"{self.package}/{label[1:]}"
        if path not in self.modules:
            package, self.package = self.package, os.path.dirname(path)
            env = self.modules[path] = self.run(path, self.names())
            for name, value in env.items():
                if isinstance(value, Recorded) and value._name is None:
                    value._name = name
            self.package = package
        return self.modules[path]

    def read(self, package):
        """The rules of a package, by name."""
        if package not in self.packages:
            self.package, self.packages[package] = package, {}
            self.run(f"{package}/BUILD.bazel", self.names())
        return self.packages[package]

    def package_of(self, path):
        folder = os.path.dirname(path)
        while not (self.root / folder / "BUILD.bazel").exists():
            folder = os.path.dirname(folder)
        return folder


def crate_root(files, package, rule):
    if "root" in rule:
        return f"{package}/{rule['root']}"
    found = [f"{package}/src/main{it}" for it in (".rs", ".rt") if (files.root / package / f"src/main{it}").exists()]
    return found[0] if len(found) == 1 else None


def candidates(rattle):
    """Every file that Qubitpage's search finds, each with the programs and tests that the BUILD files make of it.

    The paths are relative to the `rattle` folder."""
    files = BuildFiles(rattle)
    found = []
    for folder in FOLDERS:
        for path in sorted((files.root / "tests" / folder).rglob("*.rt")):
            if MAIN.search(path.read_bytes()):
                found.append(path.relative_to(files.root).as_posix())
    for path in found:
        package = files.package_of(path)
        rules = files.read(package)
        programs = {name: rule for name, rule in rules.items()
                    if rule["kind"] == "rattle_binary" and crate_root(files, package, rule) == path}
        tests = {name: rule for name, rule in rules.items()
                 if rule["kind"] == "_run_test" and rule["program"].lstrip(":") in programs}
        yield path, package, files, programs, tests


def sources(files, package, program):
    listed = program.get("srcs")
    if listed is None:
        files.package = package
        listed = files.glob(["src/**"])
    return sorted(f"{package}/{it}" for it in listed)
