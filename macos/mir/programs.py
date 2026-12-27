#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Runs the compiler's own test programs as WebAssembly modules.

The programs are every `program_test` of rattle/tests/programs and
rattle/tests/first_programs that links no C or Rust library. A program matches when its status and its standard
output are the ones that its BUILD file declares. It is refused when it can't be
built, with the reason. Anything else is a wrong answer.

With --llvm the programs go through LLVM to a Mac executable instead.

usage: programs.py [--llvm] [--json FILE] [NAME-PART]...

With no NAME-PART it fails under 109 matches, and it checks first that a
program with a changed expectation counts as wrong.
"""
import argparse
import collections
import concurrent.futures
import glob
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
RATTLE = HERE.parent.parent / "rattle"
SUITES = ["tests/programs", "tests/first_programs"]
STANDARD = ["core", "os", "access", "global", "alloc", "heap", "std"]
KIT = pathlib.Path(os.environ.get("RATTLE_KIT", pathlib.Path.home() / ".local/share/rattle/current")).resolve()


class Anything:
    """Stands for the parts of Starlark that declare no crate."""

    def __call__(self, *args, **kwargs):
        return Anything()

    def __getattr__(self, name):
        return Anything()


def declarations(package):
    """The rules that the BUILD file of a package calls, with their arguments."""
    found = []

    class Names(dict):
        def __missing__(self, name):
            import builtins

            if hasattr(builtins, name):
                return getattr(builtins, name)
            return lambda *args, **kwargs: found.append((name, kwargs))

    names = Names(PANICKED=132, OVERFLOWED=133, load=lambda *args, **kwargs: None, native=Anything(), select=lambda choices: choices["//conditions:default"],
                  glob=lambda patterns, **kwargs: sorted(p for q in patterns for p in glob.glob(q, root_dir=package, recursive=True)))
    exec((package / "BUILD.bazel").read_text(), names)
    return found


def label(text, package):
    """The package and name of a label."""
    if text.startswith(":"):
        return package, text[1:]
    path, _, name = text.removeprefix("//").partition(":")
    return RATTLE / path, name or path.rsplit("/", 1)[-1]


def crate_of(package, name):
    for rule, kwargs in declarations(package):
        if rule.startswith("rattle_") and kwargs.get("name") == name:
            return kwargs
    raise ValueError(f"no crate {name} in {package.relative_to(RATTLE)}")


class Cannot(Exception):
    pass


class Build:
    """The MIR of one program's crates, each made once in a folder."""

    def __init__(self, folder):
        self.folder, self.made, self.files = folder, {}, []

    def step(self, step, name, root, deps, output, *more):
        args = [str(KIT / "bin/rattle-host"), step, "--crate-name", name, "--target", "aarch64-linux", "--output", str(output), *more]
        args += ["--library-crates", ",".join(sorted({*STANDARD, "bump", "arena"}))]
        for dep in deps:
            own = self.folder if (self.folder / f"{dep}.interface").exists() else KIT / "lib"
            args += ["--interface", str(own / f"{dep}.interface"), "--codegen-interface", str(own / f"{dep}.{'rtc' if own == self.folder else 'codegen-interface'}")]
        ran = subprocess.run(args + [str(root)], capture_output=True, text=True, cwd=root.parent.parent)
        if ran.returncode != 0:
            lines = [line for line in ran.stderr.splitlines() if line.strip()]
            raise Cannot(f"the compiler's `{step}` step on `{name}`: {lines[0] if lines else ran.returncode}")

    def crate(self, package, name, kwargs, is_root=False):
        """Returns the names of this crate and of every crate below it."""
        key = (package, name)
        if key in self.made:
            return self.made[key]
        if kwargs.get("cc_deps") is not None or kwargs.get("rust_deps") is not None:
            raise Cannot("foreign code (C or Rust libraries)")
        below = [] if kwargs.get("uses_core") is False else ["core"]
        for dep in kwargs.get("deps", []):
            path, other = label(dep, package)
            if path.parent == RATTLE / "library" and other in STANDARD:
                below += [*STANDARD_BELOW[other], other]
            else:
                below += self.crate(path, other, crate_of(path, other))
        below = list(dict.fromkeys(below))
        found = [package / p for p in (f"src/{'main' if is_root else 'lib'}.{e}" for e in ("rs", "rt")) if (package / p).exists()]
        root = package / kwargs["root"] if "root" in kwargs else found[0]
        more = []
        if "edition" in kwargs:
            more += ["--edition", f"{name}/{kwargs['edition']}"]
        for feature in kwargs.get("crate_features", []):
            more += ["--feature", f"{name}/{feature}"]
        if not is_root:
            self.step("interface", name, root, below, self.folder / f"{name}.interface",
                      "--codegen-output", str(self.folder / f"{name}.rtc"), *more)
        output = self.folder / f"{name}.mir"
        self.step("mir", name, root, below, output, *more)
        self.files.append([name, str(output)])
        self.made[key] = [*below, name]
        return self.made[key]


STANDARD_BELOW = {"core": [], "os": ["core"], "access": ["core", "os"], "global": ["core"], "alloc": ["core", "global"],
                  "heap": ["core", "access", "os"], "std": ["core", "access", "alloc", "global", "heap", "os"]}


def programs():
    for suite in SUITES:
        for build in sorted((RATTLE / suite).rglob("BUILD.bazel")):
            for rule, kwargs in declarations(build.parent):
                if rule == "program_test" and kwargs.get("cc_deps") is None and kwargs.get("rust_deps") is None:
                    yield build.parent, kwargs


def made_by_rule(package, names, folder):
    """Writes the files that a BUILD file's `genrule` makes, and says where each is."""
    paths = {}
    for rule, kwargs in declarations(package):
        if rule == "genrule" and set(names) & set(kwargs["outs"]):
            paths.update({out: folder / f"made-{out}" for out in kwargs["outs"]})
            command = re.sub(r"\$\(location ([^)]+)\)", lambda m: str(paths[m[1]]), kwargs["cmd"])
            subprocess.run(["bash", "-c", command], check=True)
    return {name: paths.get(name, package / name) for name in names}


def run(package, kwargs, backend="wasm"):
    title = f"{package.relative_to(RATTLE / 'tests')}:{kwargs['name']}"
    folder = pathlib.Path(tempfile.mkdtemp(prefix="rattle-program-"))
    try:
        build = Build(folder)
        build.crate(package, kwargs["name"].replace(".", "_"), kwargs, is_root=True)
        job = folder / "job.json"
        given, expected = (kwargs.get(k, "").lstrip(":") for k in ("input", "output"))
        paths = made_by_rule(package, [n for n in (given, expected) if n], folder)
        given = str(paths[given]) if given else None
        job.write_text(json.dumps({"backend": backend, "name": kwargs["name"].replace(".", "_"), "files": build.files, "input": given, "arguments": kwargs.get("arguments", [str(folder)]), "variables": kwargs.get("variables", {}), "output": str(folder / "stdout")}))
        ran = subprocess.run(["node", str(HERE / "run-program.mjs"), str(job)], capture_output=True, text=True, timeout=300, cwd=folder)
        if ran.returncode != 0 or not ran.stdout:
            return title, "wrong", f"the runner stopped: {ran.stderr.strip()[-300:]}"
        answer = json.loads(ran.stdout)
        if answer.get("refused"):
            return title, "refused", answer["refused"]
        if answer.get("failed"):
            return title, "refused" if "unknown import" in answer["failed"] else "failed", answer["failed"]
        wanted = paths[expected].read_bytes() if expected else b""
        got = (folder / "stdout").read_bytes()
        status = kwargs.get("status", 0)
        if answer["status"] != status:
            return title, "wrong", f"status {answer['status']} ({answer['reason']}), declared {status}"
        if got != wanted:
            return title, "wrong", f"output {got[:80]!r}, declared {wanted[:80]!r}"
        return title, "match", ""
    except Cannot as why:
        return title, "refused", str(why)
    except subprocess.TimeoutExpired:
        return title, "wrong", "no end in 300 s"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", type=pathlib.Path)
    parser.add_argument("--llvm", action="store_true")
    parser.add_argument("only", nargs="*")
    args = parser.parse_args()
    backend = "llvm" if args.llvm else "wasm"
    chosen = [(p, k) for p, k in programs() if not args.only or any(o in f"{p}:{k['name']}" for o in args.only)]
    # The library's MIR is made once, before the programs share it.
    subprocess.run(["node", "-e", f"import({json.dumps(str(HERE / 'build.mjs'))}).then((m) => m.libraryFiles())"], check=True)
    if not args.only:
        package, kwargs = next((p, k) for p, k in chosen if p.name == "hello")
        _, kind, why = run(package, kwargs | {"status": kwargs.get("status", 0) + 1}, backend)
        print(f"control: `hello` with another declared status counts as {kind}: {why}")
        if kind != "wrong":
            return 1
    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", "4"))) as pool:
        results = list(pool.map(lambda pair: run(*pair, backend), chosen))
    count = collections.Counter(kind for _, kind, _ in results)
    for title, kind, why in results:
        if kind != "match":
            print(f"{kind:8} {title}: {why[:200]}")
    reasons = collections.Counter(
        "threads" if "threads (" in why else "system calls that the host lacks" if "system call" in why else why
        for _, kind, why in results if kind == "refused")
    for reason, n in reasons.most_common():
        print(f"refused for {reason}: {n}")
    print(f"{len(results)} programs: {count['match']} match, {count['refused']} refused, {count['wrong']} wrong, {count['failed']} failed")
    if args.json:
        args.json.write_text(json.dumps(results, indent=1) + "\n")
    short = not args.only and count["match"] < 109
    return 1 if count["wrong"] or count["failed"] or short else 0


if __name__ == "__main__":
    sys.exit(main())
