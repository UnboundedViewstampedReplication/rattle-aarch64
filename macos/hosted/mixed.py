#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reuse one separately built O3 object from baseline and O3 callers on Apple Silicon."""
import argparse
import contextlib
import itertools
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

MAC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(MAC / "llvm"), str(MAC / "optimizer"), str(MAC)]
import run as llvm
import compare
import cross
import macho
import mir_replay
import validate

EXAMPLE = Path(__file__).resolve().parent / "mixed-example"
SOURCES = {"helper": "helper.rs", "left": "caller.rs", "right": "caller.rs", "app": "app.rs"}
GRAPH = {**cross.LIBRARY, "helper": ("core", "std"), "left": ("core", "std", "helper"),
         "right": ("core", "std", "helper"), "app": ("core", "std", "left", "right")}
LEVELS = ("baseline", "o3")
O3 = ("-O3", "--no-fallback")
SEEDS = tuple(dict.fromkeys((*llvm.DEFAULTS, 319, 320)))
# What each edit replaces in the helper, and whether it changes any result.
EDITS = {"generic": ("^ 0x51", "^ 0x52", True),
         "inline": ("rotate_left(5)", "rotate_left(6)", True),
         "private": ("wrapping_mul(31)", "wrapping_mul(33)", True),
         "layout": ("    pub count: u16,\n    pub sum: u32,\n",
                    "    pub sum: u32,\n    pub count: u16,\n", False)}
# The edits after which an old caller still links. An O3 caller records a version
# of the bodies that it was given: all of them, or only the exported ones.
STILL_LINKS = {"baseline": {"generic", "inline", "private"}, "o3": set(), "o3-exports": {"private"}}
# What a compiler older than the separate stub section says when the stubs don't fit.
NO_ROOM = "error: no room for the stubs after the code"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def below(name):
    """Every crate below this one, with dependencies first."""
    seen = {}

    def visit(key):
        for dep in GRAPH[key]:
            if dep not in seen:
                visit(dep)
                seen[dep] = None

    visit(name)
    return list(seen)


def stale(krate, dependency):
    return f"`{krate}` was compiled against another version of `{dependency}`"


def edited(text, edit):
    old, new, _ = EDITS[edit]
    require(text.count(old) == 1, f"the {edit} edit doesn't match the helper once")
    return text.replace(old, new)


class Compiler:
    def __init__(self, path, work, threads=2):
        self.path, self.work, self.threads = path, work, threads
        self.writers = {}

    def call(self, step, crate, output, *args):
        command = [self.path, step, "--crate-name", crate, "--library-crates", ",".join(cross.LIBRARY),
                   "--threads", str(self.threads), "--output", output, *args]
        return subprocess.run(command, cwd=self.work, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=3600)

    def run(self, step, crate, output, *args):
        result = self.call(step, crate, output, *args)
        require(not result.returncode and not result.stdout and output.is_file(),
                f"{step} of {output.name} exited {result.returncode}: {result.stderr[:4096]}")
        return output

    def refuse(self, message, step, crate, output, *args):
        """The step has to fail for this reason and leave no output."""
        require(not output.exists(), f"{output.name} is already there")
        result = self.call(step, crate, output, *args)
        require(result.returncode == 1, f"{step} of {output.name} should be refused, "
                f"but exited {result.returncode}: {result.stderr[:4096]}")
        require(message in result.stderr and not result.stdout,
                f"{step} of {output.name} should say {message!r}: {result.stderr[:4096]}")
        require(not output.exists(), f"{step} was refused and still wrote {output.name}")
        return result.stderr.strip().replace(f"{self.work}/", "")

    def interfaces(self, name, built):
        return [arg for dep in GRAPH[name] for arg in (
            "--interface", built[dep] / (dep + ".interface"),
            "--codegen-interface", built[dep] / (dep + ".rtc"))]

    def front(self, name, root, built, folder):
        """What other crates are compiled against, and the bodies."""
        flags = self.interfaces(name, built)
        self.run("interface", name, folder / (name + ".interface"), *flags,
                 "--codegen-output", folder / (name + ".rtc"), root)
        self.run("bodies", name, folder / (name + ".bodies"), *flags,
                 "--export-output", folder / (name + ".rtg"), root)
        built[name] = folder

    def baseline(self, name, root, built, output):
        return self.run("object", name, output, "--baseline", *self.interfaces(name, built), root)

    def bodies(self, name, built, kind="bodies"):
        return [built[name] / (name + ".bodies"), *(built[d] / f"{d}.{kind}" for d in below(name))]

    def optimized(self, name, built, output, kind="bodies"):
        return self.run("object", name, output, *O3, *self.bodies(name, built, kind))

    def link(self, name, objects):
        return self.program("link", name, objects)

    def merged(self, name, roots, *flags):
        crates = [k + "=" + ",".join([str(root), *GRAPH[k]]) for k, root in roots.items()]
        return self.program("build", name, [*flags, *crates])

    def program(self, step, name, args):
        """An ELF image to inspect, and the signed Mac program to run."""
        elf = self.run(step, "app", self.work / (name + ".elf"), "--unproved", *args)
        image, program = self.mac_image(step, name, elf, args), self.work / name
        cross.check_image(image)
        subprocess.run(["/bin/sh", cross.LINK, image, program], cwd=self.work, check=True,
                       stdin=subprocess.DEVNULL, timeout=600)
        validate.check(elf, program, ["app::main"])
        return program

    def mac_image(self, step, name, elf, args):
        """The compiler's Mac assembly, the same as this checkout's macos.rt writes. An older compiler
        refuses a program whose stubs don't fit, and then only the checkout's writer is used."""
        image, spare = self.work / (name + ".s"), self.work / (name + ".writer.s")
        subprocess.run([self.work / "translator", elf, spare], check=True, timeout=120)
        result = self.call(step, "app", image, "--unproved", "--target", "aarch64-macos", *args)
        if result.returncode == 1 and result.stderr.strip().splitlines()[-1:] == [NO_ROOM]:
            self.writers[name] = "checkout macos.rt, older compiler refused"
            return spare
        require(not result.returncode and not result.stdout and image.is_file(),
                f"{step} of {image.name} exited {result.returncode}: {result.stderr[:4096]}")
        require(image.read_bytes() == spare.read_bytes(), f"the two Mac writers disagree on {name}")
        self.writers[name] = "compiler"
        return image


def reference(work, sources, name):
    """The same four sources through rustc, with checked arithmetic."""
    folder = work / ("rustc-" + name)
    folder.mkdir()
    common = ["rustc", "--edition=2024", "-Copt-level=3", "-Coverflow-checks=yes", "-Cpanic=abort",
              "--remap-path-prefix", f"{work}=.", "-L", folder]
    for crate, deps in (("helper", ()), ("left", ("helper",)), ("right", ("helper",))):
        externs = [arg for d in deps for arg in ("--extern", f"{d}={folder / f'lib{d}.rlib'}")]
        llvm.command("rustc " + crate, [*common, "--crate-type=rlib", "--crate-name", crate, *externs,
                                        sources[crate], "-o", folder / f"lib{crate}.rlib"])
    externs = [arg for d in ("left", "right") for arg in ("--extern", f"{d}={folder / f'lib{d}.rlib'}")]
    llvm.command("rustc app", [*common, "--crate-name", "app", *externs, sources["app"],
                               "-o", folder / "app"])
    return folder / "app"


def observe(program, seeds):
    """Its output for each seed: nine numbers from each caller."""
    seen = {}
    for seed in seeds:
        result = compare.run(program.name, [program, str(seed)], b"", 30)
        lines = result.stdout.decode("ascii").splitlines()
        callers = [line.split()[0] for line in lines]
        require(not result.status and not result.stderr and callers == ["left"] * 9 + ["right"] * 9,
                f"{program.name} failed at {seed}: {result!r}")
        values = [int(line.split()[1]) for line in lines]
        require(values[:9] == values[9:], f"the callers of {program.name} disagree at {seed}: {values}")
        seen[str(seed)] = values[:9]
    return seen


def code(elf, name):
    """The instructions of one linked function."""
    data = elf.read_bytes()
    found = [data[at:at + size] for label, _, size, at in validate._functions(data) if label == name]
    require(len(found) == 1, f"{elf.name} has {len(found)} functions named {name}")
    return found[0]


def check(path, library, destination, extra=()):
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"), "use an Apple Silicon Mac")
    require(not destination.exists() and not destination.is_symlink(), "choose a new output directory")
    require(len(extra) <= 128 and all(type(n) is int and 0 <= n < 2**32 for n in extra),
            "supply at most 128 additional u32 inputs")
    seeds = tuple(dict.fromkeys((*SEEDS, *extra)))
    path, library = path.resolve(strict=True), library.resolve(strict=True)
    macho.layout(path, 2)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True, timeout=60)
    identity = llvm.digest(path)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve() / "outputs"
        work.mkdir()
        with contextlib.chdir(work):
            writer_source = mir_replay.translator(Path("."))
        report = matrix(Compiler(path, work), library, seeds)
        require(identity == llvm.digest(path), "the compiler changed during the comparison")
        report.update(macos=platform.mac_ver()[0], compiler_sha256=identity, writer_source_sha256=writer_source,
                      rustc=llvm.command("rustc", ["rustc", "-vV"]).splitlines()[0])
        (work / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        work.rename(destination)
    return report


def matrix(rattle, library, seeds):
    work = rattle.work
    sources, roots, built, objects = {}, {}, {}, {}
    for name, filename in SOURCES.items():
        sources[name] = work / filename
        shutil.copyfile(EXAMPLE / filename, sources[name])
    for name in GRAPH:
        roots[name] = sources.get(name, library / name / "src/lib.rt")
        require("," not in str(roots[name]) and roots[name].is_file(), f"missing or unusable {roots[name]}")
    report = {"scope": "unproved builds and a finite comparison with rustc", "proved": False,
              "sources_sha256": {n: llvm.digest(roots[n]) for n in GRAPH}, "refused": {}, "programs": {}}
    refused, programs = report["refused"], report["programs"]

    # Each crate is compiled by itself here, once for each level.
    parts = work / "parts"
    parts.mkdir()
    for name, root in roots.items():
        print(f"Building {name}", flush=True)
        rattle.front(name, root, built, parts)
        objects[name, "baseline"] = rattle.baseline(name, root, built, parts / (name + ".baseline"))
        objects[name, "o3"] = rattle.optimized(name, built, parts / (name + ".o3"))
    for name in ("left", "right"):
        objects[name, "o3-exports"] = rattle.optimized(name, built, parts / (name + ".o3-exports"), "rtg")
    helper = objects["helper", "o3"]
    report["helper_object_sha256"] = reused = llvm.digest(helper)

    def choose(app, left, right, helper=helper, library="o3"):
        return [*(objects[n, library] for n in cross.LIBRARY), helper,
                objects["left", left], objects["right", right], objects["app", app]]

    def passed(name, program, expected, **about):
        require(observe(program, seeds) == expected, f"{name} disagrees with rustc")
        programs[name] = {"elf_sha256": llvm.digest(work / (name + ".elf")),
                          "mach_o_sha256": llvm.digest(program),
                          "mac_writer": rattle.writers[name], **about}
        print("PASS", name, flush=True)

    expected = observe(reference(work, sources, "original"), seeds)
    report["expected"] = expected

    # An O3 crate copies the bodies below it, so it can't be above a baseline object.
    for app, left, right in itertools.product(LEVELS, repeat=3):
        name = f"app-{app}-left-{left}-right-{right}"
        chosen = choose(app, left, right)
        if app == "o3" and "baseline" in (left, right):
            krate = "left" if left == "baseline" else "right"
            refused[name] = rattle.refuse(stale("app", krate), "link", "app", work / name, "--unproved", *chosen)
        else:
            passed(name, rattle.link(name, chosen), expected, helper="o3", app=app, left=left, right=right)

    # Merged builds, against programs linked from the separate objects.
    passed("separate-baseline", rattle.link("separate-baseline", choose(
        "baseline", "baseline", "baseline", objects["helper", "baseline"], "baseline")), expected)
    passed("merged-baseline", rattle.merged("merged-baseline", roots, "--baseline"), expected)
    passed("merged-o3", rattle.merged("merged-o3", roots, *O3), expected)
    whole = rattle.run("object", "app", parts / "whole.o3", *O3, "--whole-program", *rattle.bodies("app", built))
    passed("merged-whole-program", rattle.link("merged-whole-program", [whole]), expected)
    report["merged_equals_separate"] = {
        "baseline": programs["merged-baseline"]["elf_sha256"] == programs["separate-baseline"]["elf_sha256"],
        "o3": programs["merged-o3"]["elf_sha256"] == programs["app-o3-left-o3-right-o3"]["elf_sha256"]}
    require(report["merged_equals_separate"]["baseline"], "the merged and separate baseline programs differ")

    # Both kinds of caller run the one O3 copy, and not baseline code.
    mixed = "app-baseline-left-baseline-right-o3"
    shared = code(work / (mixed + ".elf"), "helper::plain")
    require(shared == code(work / "app-baseline-left-baseline-right-baseline.elf", "helper::plain"),
            "the callers got different code for helper::plain")
    require(shared != code(work / "separate-baseline.elf", "helper::plain"),
            "the O3 helper has baseline code for helper::plain")

    # A missing version: this helper has the same source, and no bodies went into its object.
    plain = objects["helper", "baseline"]
    for kind in STILL_LINKS:
        name = "helper-baseline-callers-" + kind
        chosen = choose("baseline", kind, kind, plain)
        if kind == "baseline":
            passed(name, rattle.link(name, chosen), expected, helper="baseline", callers=kind)
        else:
            refused[name] = rattle.refuse(stale("left", "helper"), "link", "app", work / name,
                                          "--unproved", *chosen)
    for kind in STILL_LINKS:
        name = "helper-missing-callers-" + kind
        chosen = [it for it in choose("baseline", kind, kind) if it != helper]
        refused[name] = rattle.refuse("`left` depends on `helper`, whose object is missing", "link", "app",
                                      work / name, "--unproved", *chosen)
    inputs = [it for it in rattle.bodies("right", built) if it.name != "helper.bodies"]
    refused["right-without-helper-bodies"] = rattle.refuse(
        "no codegen interface declares the item", "object", "right", work / "right-without-helper-bodies",
        *O3, *inputs)
    inputs = [built[d] / "helper.rtg" if d == "helper" else built[d] / (d + ".bodies")
              for d in ("app", *below("app"))]
    refused["whole-program-helper-export"] = rattle.refuse(
        "lacks some of its crate's bodies", "object", "app", work / "whole-program-helper-export",
        *O3, "--whole-program", *inputs)

    # A changed version: only the helper is rebuilt, and then only its O3 caller.
    # Exported bodies hold their source's path, so each edit takes the original's place.
    root = sources["helper"]
    original = root.read_text()
    for edit, (_, _, visible) in EDITS.items():
        folder = work / ("helper-" + edit)
        folder.mkdir()
        root.write_text(edited(original, edit))
        after = dict(built)
        rattle.front("helper", root, after, folder)
        new = rattle.optimized("helper", after, folder / "helper.o3")
        wanted = observe(reference(work, sources, edit), seeds)
        root.write_text(original)
        require((wanted != expected) == visible, f"unexpected effect of the {edit} edit")
        for kind, allowed in STILL_LINKS.items():
            name = f"edited-{edit}-callers-{kind}"
            chosen = choose("baseline", kind, kind, new)
            if edit in allowed:
                passed(name, rattle.link(name, chosen), wanted, helper="o3", callers=kind, edit=edit)
            else:
                refused[name] = rattle.refuse(stale("left", "helper"), "link", "app", work / name,
                                              "--unproved", *chosen)

        name = f"edited-{edit}-mixed"
        first = "right" if edit in STILL_LINKS["baseline"] else "left"
        refused[name] = rattle.refuse(stale(first, "helper"), "link", "app", work / name, "--unproved",
                                      *choose("baseline", "baseline", "o3", new))
        if edit in STILL_LINKS["baseline"]:
            again = rattle.optimized("right", after, folder / "right.o3")
            chosen = [again if it == objects["right", "o3"] else it
                      for it in choose("baseline", "baseline", "o3", new)]
            passed(name + "-repaired", rattle.link(name + "-repaired", chosen), wanted,
                   helper="o3", left="baseline", right="o3", edit=edit)

    require(reused == llvm.digest(helper), "the helper's object changed")
    require(report["sources_sha256"] == {n: llvm.digest(roots[n]) for n in GRAPH},
            "a source changed during the comparison")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("--library", type=Path, default=cross.ROOT / "library",
                        help="matching Rattle source library, default rattle/library")
    parser.add_argument("--input", type=int, action="append", default=[], help="extra decimal u32")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new directory")
    args = parser.parse_args()
    try:
        report = check(args.compiler, args.library, args.output.absolute(), args.input)
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"mixed objects: {error}\n")
    print(f"PASS {len(report['programs'])} programs on {len(report['expected'])} inputs, "
          f"{len(report['refused'])} refused")


if __name__ == "__main__":
    main()
