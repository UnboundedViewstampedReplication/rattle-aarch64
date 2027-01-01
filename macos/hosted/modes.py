#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run every approved mode of the hosted compiler on Apple Silicon, and refuse every other one."""
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
import contextlib
import itertools
import json
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile

import mixed
from mixed import MAC, require
import compare
import cross
import macho
import mir_replay
import validate
import writer
import run as llvm

EXAMPLE = Path(__file__).resolve().parent / "modes-example"
KERNELS = ("signed", "divide", "count", "branch", "switch", "repeat", "long", "float", "sum", "sort",
           "generic", "dynamic", "text", "aligned", "large", "spread")
# `many` has no line of its own, since `spread` calls it. The crate above can make copies of `generic`.
COMPARED = (*(it for it in KERNELS if it != "generic"), "many")
# What each generator leaves to the baseline one: first as its notes say, then as its machine code
# shows. With no fuel, the notes say nothing. A build then uses the baseline generator for all, and a
# verdict only for what Quick can't compile.
ALL = {*KERNELS, "many", "low", "choose", "scramble"}
LEFT = {"baseline": (set(), ALL), "quick": ({"large"}, {"large"}), "o3": ({"many", "spread"}, {"many", "spread"}),
        "quick-fuel": (set(), ALL), "quick-fuel-verdict": (set(), {"large"})}
# `stp x29, x30, [sp, #-16]!` and `mov x29, sp`. Only the baseline generator starts a function so.
FRAME = struct.pack("<2I", 0xa9bf7bfd, 0x910003fd)
# The profile says that these ran, the first most often.
HOT = {"kernels": ("many", "sort", "divide"), "steps": ("spread", "low")}
GRAPH = {**cross.LIBRARY, "kernels": ("core", "std"), "app": ("core", "std", "kernels")}

STEPS = ("build", "object", "link", "verdict")
LEVELS = {"quick": (), "o3": ("-O3",), "baseline": ("--baseline",), "o3+baseline": ("-O3", "--baseline")}
SWITCHES = {"whole-program": ("--whole-program",), "no-fallback": ("--no-fallback",), "fuel": ("--fuel", "0"),
            "profile": ("--profile", "ran.profile"), "macos": ("--target", "aarch64-macos"), "mir": ("--mir",),
            "incremental": ("--incremental",), "unproved": ("--unproved",)}
# With this fuel, Quick still compiles each function, but shares more generic code.
SCARCE = {"scarce-fuel": ("--fuel", "1")}
# Each reason to refuse a command line, and when it holds. A combination is approved if none does.
RULES = {
    "takes only one of `-O3` and `--baseline`": lambda step, level, on: level == "o3+baseline",
    "only -O3 takes a `--profile`": lambda step, level, on: "profile" in on and level != "o3",
    "has no verdict, so it needs `--unproved`":
        lambda step, level, on: step in ("build", "link") and "unproved" not in on,
    "only a step that writes an unproved executable takes `--unproved`":
        lambda step, level, on: step in ("object", "verdict") and "unproved" in on,
    "only `build` takes `--incremental`": lambda step, level, on: "incremental" in on and step != "build",
    "take `--fuel`, `-O3` or `--baseline`":
        lambda step, level, on: step == "link" and (level != "quick" or "fuel" in on),
    "only a dev build takes `--fuel`": lambda step, level, on: "fuel" in on and level != "quick",
    "`--whole-program` needs `-O3`": lambda step, level, on: "whole-program" in on and level != "o3",
    "`--no-fallback` needs `-O3`, or a dev build's verdict":
        lambda step, level, on: "no-fallback" in on and level != "o3" and (step, level) != ("verdict", "quick"),
    "`-O3` takes neither `--incremental`": lambda step, level, on: "incremental" in on and level == "o3",
    "only a verdict with no `--image` takes `--mir`": lambda step, level, on: "mir" in on and step != "verdict",
    "only `build` and `link`, not incremental, take `--target aarch64-macos`":
        lambda step, level, on: "macos" in on and (step not in ("build", "link") or "incremental" in on),
}
NOTE = re.compile(r"note: `(\w+::\w+)` is left to the baseline generator \((.+)\)$")
MISSING = "not-there"


def combinations():
    """Each step at each level, with any of the switches."""
    names = list(SWITCHES)
    for step, level in itertools.product(STEPS, LEVELS):
        for size in range(len(names) + 1):
            for on in itertools.combinations(names, size):
                yield step, level, on


def reasons(step, level, on):
    return [reason for reason, holds in RULES.items() if holds(step, level, on)]


def words(level, on):
    return [*LEVELS[level], *(word for name in on for word in (SWITCHES | SCARCE)[name])]


def title(step, level, on):
    return "-".join([step, level.replace("+", "-"), *(name for name in on if name != "unproved")])


def generator(step, level, on):
    if "fuel" not in on:
        return level
    return "quick-fuel-verdict" if step == "verdict" else "quick-fuel"


def item_id(*path):
    """What the compiler calls an item, as in rattle/compiler/base/src/item.rt."""
    value = 0xcbf2_9ce4_8422_2325
    for byte in b"".join(it.encode() + b"\xff" for it in path):
        value = (value ^ byte) * 0x100_0000_01b3 % 2**64
    return value


def ran():
    """A profile, whose lines rattle/compiler/backend/profile/src/lib.rt describes."""
    return "".join(f"f {item_id(krate, name):x} 1 {count} {krate}::{name}\n"
                   for krate, names in HOT.items() for count, name in zip("zug", names))


def left_to_baseline(notes):
    """The functions of the example that a pass gave up on, with its reason."""
    found = (NOTE.search(line) for line in notes.splitlines())
    return {it[1]: it[2] for it in found if it and it[1].split("::")[0] in ("kernels", "app", "steps")}


def baseline_code(elf, crate):
    """For each function of a crate, whether each copy starts as only the baseline generator's code does."""
    data, found = elf.read_bytes(), collections.defaultdict(list)
    for label, _, _, at in validate._functions(data):
        owner, _, name = label.partition("::")
        if owner == crate:
            found[name].append(data.startswith(FRAME, at))
    return found


def check_generators(name, elf, crate, names, kind, said):
    """The notes and the machine code both have to show what this generator leaves. Returns them."""
    noted, made = left_to_baseline(said), baseline_code(elf, crate)
    require(made.keys() >= set(names), f"{name} lacks {set(names) - made.keys()}")
    code = {it for it in names if any(made[it])}
    in_notes, in_code = LEFT[kind]
    require(noted.keys() == {f"{crate}::{it}" for it in in_notes}, f"{name} has other notes: {noted}")
    require(code == in_code & set(names), f"{name} has baseline code for {sorted(code)}")
    about = {"generator": kind, "notes": noted, "baseline_code": sorted(code)}
    if "generic" in made:
        about["generic_copies"] = {"baseline": sum(made["generic"]), "other": made["generic"].count(False)}
    return about


class Compiler(mixed.Compiler):
    """`mixed.py`'s, for this graph, which also keeps what each step said."""

    def __init__(self, path, work, threads):
        super().__init__(path, work, threads)
        self.said, self.leftovers = {}, []

    def call(self, step, crate, output, *args):
        result = super().call(step, crate, output, *args)
        self.said[output.name] = result.stderr
        return result

    def mac_image(self, step, name, elf, args):
        image = super().mac_image(step, name, elf, args)
        if self.writers[name] != "compiler" and (self.work / (name + ".s")).exists():
            self.leftovers.append(name)
        return image

    def interfaces(self, name, built):
        return [arg for dep in GRAPH[name] for arg in (
            "--interface", built / (dep + ".interface"), "--codegen-interface", built / (dep + ".rtc"))]

    def front(self, name, root, built):
        flags = self.interfaces(name, built)
        self.run("interface", name, built / (name + ".interface"), *flags,
                 "--codegen-output", built / (name + ".rtc"), root)
        self.run("bodies", name, built / (name + ".bodies"), *flags,
                 "--export-output", built / (name + ".rtg"), root)

    def object(self, name, root, built, output, level, on=()):
        flags = ["--notes", *words(level, on)]
        if level == "baseline":
            inputs = [*self.interfaces(name, built), root]
        else:
            kind = "rtg" if level == "quick" else "bodies"
            inputs = [built / (name + ".bodies"), *(built / f"{dep}.{kind}" for dep in reversed(below(name)))]
        return self.run("object", name, output, *flags, *inputs)

    def translated(self, name, elf):
        """A signed Mac program of an ELF image that the compiler wrote no Mac assembly for."""
        image, program = self.work / (name + ".s"), self.work / name
        subprocess.run([self.work / "translator", elf, image], check=True, timeout=120)
        cross.check_image(image)
        subprocess.run(["/bin/sh", cross.LINK, image, program], cwd=self.work, check=True,
                       stdin=subprocess.DEVNULL, timeout=600)
        return program


def below(name):
    """Every crate below this one, with dependencies first."""
    seen = []
    for dep in GRAPH[name]:
        seen += [it for it in (*below(dep), dep) if it not in seen]
    return seen


def routes(rattle, inputs, threads):
    """Give the compiler every combination. A refusal has to come from the options alone, so it gets
    inputs that the step takes. An approved one gets a missing input, which it has to reach."""
    folder = rattle.work / "routes"
    folder.mkdir()
    refused, approved = collections.Counter(), []
    missing = {"build": [f"app={MISSING}"], "verdict": ["--logic-hashes", MISSING, MISSING]}

    def attempt(numbered):
        number, (step, level, on) = numbered
        why = reasons(step, level, on)
        out = folder / str(number)
        out.mkdir()
        given = inputs[step] if why else missing.get(step, [MISSING])
        result = rattle.call(step, "app", out / "output", *words(level, on), *given)
        where = title(step, level, on)
        # An incremental build also answers on its standard output.
        answer = "failed\n" if not why and "incremental" in on else ""
        require(result.returncode == 1 and result.stdout == answer and "error: " in result.stderr,
                f"{where} should be refused, but exited {result.returncode}: {result.stderr[:4096]}")
        require(not list(out.iterdir()), f"{where} was refused and left {sorted(out.iterdir())}")
        out.rmdir()
        found = [reason for reason in why if reason in result.stderr]
        if why:
            require(len(found) == 1, f"{where} should say one of {why}: {result.stderr[:4096]}")
        else:
            require(MISSING in result.stderr, f"{where} didn't reach its input: {result.stderr[:4096]}")
        return found, (step, level, on)

    with ThreadPoolExecutor(threads) as pool:
        for found, it in pool.map(attempt, enumerate(combinations())):
            if found:
                refused[f"{it[0]}: {found[0]}"] += 1
            else:
                approved.append(it)
    return refused, approved


def observe(program, seeds):
    """What each function gave for each seed."""
    seen = {}
    for seed in seeds:
        result = compare.run(program.name, [program, str(seed)], b"", 30)
        lines = [line.partition(" ") for line in result.stdout.decode("ascii").splitlines()]
        require(not result.status and not result.stderr and tuple(it[0] for it in lines) == KERNELS,
                f"{program.name} failed at {seed}: {result!r}")
        seen[str(seed)] = {name: value for name, _, value in lines}
    return seen


def reference(work, sources, level):
    """The same two sources through rustc, with checked arithmetic."""
    folder = work / f"rustc-{level}"
    folder.mkdir()
    common = ["rustc", "--edition=2024", f"-Copt-level={level}", "-Coverflow-checks=yes", "-Cpanic=abort",
              "--remap-path-prefix", f"{work}=."]
    library = folder / "libkernels.rlib"
    llvm.command("rustc kernels", [*common, "--crate-type=rlib", "--crate-name=kernels", sources["kernels"],
                                   "-o", library])
    llvm.command("rustc app", [*common, "--crate-name=app", "--extern", f"kernels={library}", sources["app"],
                               "-o", folder / "app"])
    return folder / "app"


class Results:
    """Runs each program that differs from the ones before, and compares it to rustc."""

    def __init__(self, rattle, seeds, expected):
        self.rattle, self.seeds, self.expected = rattle, seeds, expected
        self.programs, self.first = {}, {}

    def add(self, name, elf, make, said, kind):
        digest = llvm.digest(elf)
        about = {"elf_sha256": digest, **check_generators(name, elf, "kernels", COMPARED, kind, said)}
        if digest in self.first:
            about["same_as"] = self.first[digest]
        else:
            program = make()
            validate.check(elf, program, ["app::main", *(f"kernels::{it}" for it in plain(elf))])
            seen = observe(program, self.seeds)
            for seed, name_, in itertools.product(seen, KERNELS):
                require(seen[seed][name_] == self.expected[seed][name_],
                        f"{name}: {name_} disagrees with rustc at {seed}: {seen[seed][name_]}")
            about["mac_writer"] = self.rattle.writers.get(name, "writer.py")
            self.first[digest] = name
        self.programs[name] = about
        print("PASS", name, *(["same file as", about["same_as"]] if "same_as" in about else []), flush=True)


def plain(elf):
    """The example's functions that have one symbol. A generic one can have several, or none."""
    names = collections.Counter(it[0] for it in validate.symbols(elf))
    return [it for it in KERNELS if names[f"kernels::{it}"] == 1]


def merged(rattle, results, approved, library, sources):
    """Every approved `build`, from the source of all nine crates."""
    roots = {**library, **sources}
    crates = [k + "=" + ",".join([str(root), *GRAPH[k]]) for k, root in roots.items()]
    for level, on in sorted({(level, tuple(it for it in on if it not in ("macos", "unproved")))
                             for step, level, on in approved if step == "build"}):
        name, elf = title("build", level, on), rattle.work / (title("build", level, on) + ".elf")
        args = ["--notes", *words(level, on), *crates]
        if "incremental" in on:
            said = again(rattle, elf, args, sources["kernels"])
            results.add(name, elf, lambda: rattle.translated(name, elf), said, generator("build", level, on))
            continue
        rattle.run("build", "app", elf, "--unproved", *args)
        image = rattle.mac_image("build", name, elf, args)
        results.add(name, elf, lambda: linked(rattle, name, image), rattle.said[elf.name],
                    generator("build", level, on))


def linked(rattle, name, image):
    cross.check_image(image)
    subprocess.run(["/bin/sh", cross.LINK, image, rattle.work / name], cwd=rattle.work, check=True,
                   stdin=subprocess.DEVNULL, timeout=600)
    return rattle.work / name


def again(rattle, elf, args, source):
    """The first build has an edited function, and the second the original one."""
    text = source.read_text()
    require(text.count("item ^ 0x55") == 1, "the edit doesn't match the kernels once")
    source.write_text(text.replace("item ^ 0x55", "item ^ 0x56"))
    command = [rattle.path, "build", "--crate-name", "app", "--library-crates", ",".join(cross.LIBRARY),
               "--threads", str(rattle.threads), "--output", elf, "--unproved", *args]
    with tempfile.TemporaryFile("w+") as errors, \
            subprocess.Popen(command, cwd=rattle.work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=errors, text=True) as proc:
        try:
            require(proc.stdout.readline() == "ok\n", "the first incremental build failed")
            first = llvm.digest(elf)
            source.write_text(text)
            proc.stdin.write("\n")
            proc.stdin.flush()
            require(proc.stdout.readline() == "ok\n", "the second incremental build failed")
            proc.stdin.close()
            require(not proc.stdout.read() and proc.wait(timeout=600) == 0, "the incremental build failed")
        finally:
            source.write_text(text)
            if proc.poll() is None:
                proc.kill()
        errors.seek(0)
        said = errors.read()
    require(first != llvm.digest(elf), "the edit didn't change the executable")
    return said


def separate(rattle, results, approved, library, sources, refused):
    """Every approved `object`, and each way to put the levels of three layers together."""
    roots, built, objects = {**library, **sources}, rattle.work / "parts", {}
    built.mkdir()
    for name, root in roots.items():
        print("Compiling", name, flush=True)
        rattle.front(name, root, built)
        for level in ("baseline", "quick", "o3"):
            objects[name, level] = rattle.object(name, root, built, built / f"{name}.{level}", level)

    def link(name, chosen, notes, kind):
        elf = rattle.run("link", "app", rattle.work / (name + ".elf"), "--unproved", *chosen)
        image = rattle.mac_image("link", name, elf, chosen)
        results.add(name, elf, lambda: linked(rattle, name, image), "".join(map(rattle.said.get, notes)),
                    kind)

    # A crate above the baseline copies bodies from those below, so each has to record a version of its own.
    for app, kernels, below_ in itertools.product(("baseline", "quick", "o3"), repeat=3):
        name = f"link-app-{app}-kernels-{kernels}-library-{below_}"
        chosen = [*(objects[it, below_] for it in cross.LIBRARY), objects["kernels", kernels], objects["app", app]]
        lacks = [(it, dep) for it, own, deps in (("kernels", kernels, {"library": below_}),
                                                 ("app", app, {"library": below_, "kernels": kernels}))
                 for dep, level in deps.items() if own != "baseline" and level == "baseline"]
        if lacks:
            said = rattle.refuse("was compiled against another version of", "link", "app", rattle.work / name,
                                 "--unproved", *chosen)
            require(any(f"`{it}` was compiled" in said for it, _ in lacks), f"{name} blames another crate: {said}")
            refused[name] = said
        else:
            link(name, chosen, [f"kernels.{kernels}", f"app.{app}"], kernels)

    for level, on in sorted({(level, on) for step, level, on in approved if step == "object"}):
        name = title("object", level, on)
        if "whole-program" in on:
            chosen = [rattle.object("app", None, built, built / name, level, on)]
            link(name, chosen, [name], generator("object", level, on))
            continue
        own = [rattle.object(it, roots[it], built, built / f"{name}-{it}", level, on) for it in ("kernels", "app")]
        under = "baseline" if level == "baseline" else "o3"
        link(name, [*(objects[it, under] for it in cross.LIBRARY), *own], [it.name for it in own],
             generator("object", level, on))


PRELUDE = '#[lang = "prelude"] pub mod prelude {}\n'
PROVED = ("low", "choose", "scramble", "large", "spread")
CONTRACT = re.compile(r"\n    ensures \{[^\n]*\}(?=\n\{)")


def answers(work):
    """What rustc gives for the proved functions, without their contracts."""
    text, count = CONTRACT.subn("", (EXAMPLE / "steps.rt").read_text())
    require(count == 1 and "ensures" not in text, "unexpected contract in steps.rt")
    source = work / "steps-reference.rs"
    source.write_text(text + "\nfn main() {\n" + "".join(
        f'    for x in {list(mixed.SEEDS)} {{ println!("{it} {{x}} {{}}", {it}(x)); }}\n' for it in PROVED) + "}\n")
    llvm.command("rustc steps", ["rustc", "--edition=2024", "-Copt-level=3", "--remap-path-prefix", f"{work}=.",
                                 source, "-o", work / "steps-reference"])
    lines = llvm.command("steps", [work / "steps-reference"]).splitlines()
    return [(name, int(x), int(value)) for name, x, value in map(str.split, lines)]


def proved_main(cases):
    """It exits with the number of the first answer that is wrong, or with 0."""
    require(len(cases) < 255, "too many cases for an exit status")
    tests = "".join(f"    if steps::{name}({x}) != {value} {{\n        return {number};\n    }}\n"
                    for number, (name, x, value) in enumerate(cases, 1))
    return f"fn main() -> u8 {{\n{tests}    0\n}}\n"


class Proofs:
    """The steps up to a verdict, over a `core` that has only the empty prelude of the prover's tests."""

    def __init__(self, rattle, logic, folder):
        self.rattle, self.folder = rattle, folder
        pins = logic / "hashes"
        names = [line.split()[0] for line in pins.read_text().splitlines()]
        self.logic = ["--logic-hashes", pins, *(word for it in names for word in ("--logic", f"{it}={logic / it}"))]
        self.tactic = MAC / "package/dev/host/Lib.antt"
        folder.mkdir()
        result = rattle.call("logic", "app", folder / "checked", *self.logic)
        require(not result.returncode and (folder / "checked").is_dir(),
                f"logic exited {result.returncode}: {result.stderr[:4096]}")
        self.logic += ["--checked-logic", folder / "checked"]

    def path(self, name, kind):
        return self.folder / f"{name}.{kind}"

    def crate(self, name, text, deps):
        """Returns why its theorem is refused, or nothing."""
        root, call = self.folder / (name + ".rt"), self.rattle.run
        root.write_text(text)
        faces = [word for dep in deps for word in (
            "--interface", self.path(dep, "interface"), "--codegen-interface", self.path(dep, "rtc"))]
        given = [word for dep in deps for word in ("--contracts", self.path(dep, "contracts"))]
        call("interface", name, self.path(name, "interface"), *faces, "--codegen-output", self.path(name, "rtc"), root)
        call("bodies", name, self.path(name, "bodies"), *faces, root)
        if name != "app":
            call("contracts", name, self.path(name, "contracts"), *faces, *given, *self.logic, root)
            given += ["--contracts", self.path(name, "contracts")]
        theorem = [*faces, *given, *self.logic, "--antt", f"Lib.antt={self.tactic}", root]
        result = self.rattle.call("theorem", name, self.path(name, "theorem"), *theorem)
        if result.returncode:
            require(result.returncode == 1 and not self.path(name, "theorem").exists(),
                    f"the theorem of {name} exited {result.returncode} or left a file")
            return result.stderr
        if name != "app":
            call("typing", name, self.path(name, "typing"), *given, *self.logic, self.path(name, "theorem"))
        return None

    def inputs(self):
        bodies = [word for it in ("core", "steps", "app") for word in ("--bodies", self.path(it, "bodies"))]
        return [*self.logic, *bodies, self.path("core", "typing"), self.path("steps", "typing"),
                self.path("app", "theorem")]


def verdicts(rattle, approved, logic, refused):
    """Every approved `verdict` of a small program that carries rustc's answers."""
    proofs, cases = Proofs(rattle, logic, rattle.work / "proofs"), answers(rattle.work)
    steps = (EXAMPLE / "steps.rt").read_text()
    for name, text, deps in (("core", PRELUDE, ()), ("steps", steps, ("core",)),
                             ("app", proved_main(cases), ("core", "steps"))):
        why = proofs.crate(name, text, deps)
        require(why is None, f"the theorem of {name} was refused: {why}")
    programs, first, mir = {}, {}, {}
    for level, on in sorted({(level, on) for step, level, on in approved if step == "verdict"}):
        name = title("verdict", level, on)
        flags = ["--notes", *words(level, on)]
        output = rattle.run("verdict", "app", rattle.work / (name + (".mir" if "mir" in on else ".elf")),
                            *flags, *proofs.inputs())
        digest = llvm.digest(output)
        if "mir" in on:
            mir[name] = digest
            continue
        about = programs[name] = {"elf_sha256": digest, **check_generators(
            name, output, "steps", (*PROVED, "many"), generator("verdict", level, on), rattle.said[output.name])}
        if digest in first:
            about["same_as"] = first[digest]
        else:
            first[digest] = name
            require(exit_status(rattle.translated(name, output)) == 0, f"{name} disagrees with rustc")
        print("PASS", name, flush=True)
    require(len(set(mir.values())) == 1, "the level changed the proved MIR")

    # The program has to notice a wrong answer, and a false contract gets no theorem to give a verdict.
    last = len(cases)
    name, x, value = cases[-1]
    why = proofs.crate("app", proved_main([*cases[:-1], (name, x, value ^ 1)]), ("core", "steps"))
    require(why is None, f"the theorem of the control was refused: {why}")
    for level in ("quick", "o3", "baseline"):
        elf = rattle.run("verdict", "app", rattle.work / f"control-{level}.elf", *words(level, ()), *proofs.inputs())
        status = exit_status(rattle.translated(f"control-{level}", elf))
        require(status == last, f"the {level} control exited {status}, not {last}")
    good = proofs.inputs()
    for level in ("quick", "o3", "baseline"):
        missing = [it for it in good if it != proofs.path("steps", "typing")]
        refused[f"verdict-{level}-without-steps"] = rattle.refuse(
            "do not show one build", "verdict", "app", rattle.work / f"without-{level}", *words(level, ()), *missing)
    false = steps.replace("bit_and x 255", "bit_and x 254")
    require(false != steps, "the contract to falsify is gone")
    why = proofs.crate("steps", false, ("core",))
    require(why and "low" in why, "a false contract got a theorem")
    refused["theorem-false-contract"] = why.strip().replace(f"{rattle.work}/", "")
    return {"programs": programs, "mir_sha256": next(iter(mir.values())), "mir_modes": sorted(mir),
            "answers": len(cases)}


def second_try(rattle, core, refused):
    """O3 gives up its copies of one generic function here. `--no-fallback` has to refuse that."""
    source, built = rattle.work / "copies.rt", rattle.work / "parts"
    shutil.copyfile(EXAMPLE / "copies.rt", source)
    crates = [f"core={core}", f"app={source},core"]
    faces = ["--interface", built / "core.interface", "--codegen-interface", built / "core.rtc"]
    bodies = rattle.run("bodies", "app", built / "copies.bodies", *faces, source)
    for scope, flags in {"each": ("-O3",), "whole": ("-O3", "--whole-program")}.items():
        for step, inputs in (("build", ["--unproved", *crates]), ("object", [bodies, built / "core.bodies"])):
            name = f"{step}-second-try-{scope}"
            output = rattle.run(step, "app", rattle.work / name, *flags, *inputs)
            require(re.search("(no specialized copies|nothing is specialized)", rattle.said[name]),
                    f"{name} needed no second try: {rattle.said[name]}")
            if step == "object":
                objects = [output] if scope == "whole" else [built / "core.o3", output]
                output = rattle.run("link", "app", rattle.work / (name + ".elf"), "--unproved", *objects)
            require(exit_status(rattle.translated(name + "-mac", output)) == 42, f"{name} should exit with 42")
            refused[name + "-no-fallback"] = rattle.refuse("frame", step, "app", rattle.work / (name + "-refused"),
                                                           *flags, "--no-fallback", *inputs)
            print("PASS", name, flush=True)


def exit_status(program):
    result = compare.run(program.name, [program], b"", 30)
    require(not result.stdout and not result.stderr, f"{program.name} printed {result!r}")
    return result.status


def check(path, library, logic, destination, threads):
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"), "use an Apple Silicon Mac")
    require(not destination.exists() and not destination.is_symlink(), "choose a new output directory")
    path, library, logic = (it.resolve(strict=True) for it in (path, library, logic))
    macho.layout(path, 2)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True, timeout=60)
    identity = llvm.digest(path)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve() / "outputs"
        work.mkdir()
        with contextlib.chdir(work):
            writer_source = writer.translator(mir_replay)
        report = matrix(Compiler(path, work, threads), library, logic)
        require(identity == llvm.digest(path), "the compiler changed during the comparison")
        report.update(macos=platform.mac_ver()[0], compiler_sha256=identity, writer_source_sha256=writer_source,
                      rustc=llvm.command("rustc", ["rustc", "-vV"]).splitlines()[0])
        (work / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        work.rename(destination)
    return report


def matrix(rattle, library, logic):
    work, sources = rattle.work, {}
    for name in ("kernels", "app"):
        sources[name] = work / (name + ".rs")
        shutil.copyfile(EXAMPLE / (name + ".rs"), sources[name])
    below_ = {name: library / name / "src/lib.rt" for name in cross.LIBRARY}
    require(all("," not in str(it) and it.is_file() for it in below_.values()), "missing or unusable library")
    (work / "ran.profile").write_text(ran())

    inputs = {"build": [f"app={sources['app']}"], "object": [sources["app"]], "link": [sources["app"]],
              "verdict": [sources["app"]]}
    refusals, approved = routes(rattle, inputs, rattle.threads)
    print(f"PASS {sum(refusals.values())} combinations refused, {len(approved)} approved", flush=True)

    expected = observe(reference(work, sources, 3), mixed.SEEDS)
    require(expected == observe(reference(work, sources, 0), mixed.SEEDS), "two levels of rustc disagree")
    results, refused = Results(rattle, mixed.SEEDS, expected), {}
    also = [("build", "quick", ("scarce-fuel", "unproved")), ("object", "quick", ("scarce-fuel",))]
    merged(rattle, results, [*approved, *also], below_, sources)
    separate(rattle, results, [*approved, *also], below_, sources, refused)
    second_try(rattle, below_["core"], refused)
    proved = verdicts(rattle, approved, logic, refused)
    # Each of these switches has to change the executable.
    files = {it: about["elf_sha256"] for it, about in {**results.programs, **proved["programs"]}.items()}
    for name, switch in (("build-quick", "fuel"), ("build-quick", "scarce-fuel"), ("object-quick", "fuel"),
                         ("object-quick", "scarce-fuel"), ("verdict-quick", "fuel"), ("build-o3", "whole-program"),
                         ("build-o3", "profile"), ("build-o3-whole-program", "profile"), ("object-o3", "profile"),
                         ("verdict-o3", "profile")):
        require(files[f"{name}-{switch}"] != files[name], f"{switch} doesn't change {name}")
    # A crate that has the fuel gets copies of a generic function. Otherwise all callers share one.
    for name, copies in (("build-quick", {"baseline": 0, "other": 2}), ("build-baseline", {"baseline": 1, "other": 0}),
                         ("build-quick-scarce-fuel", {"baseline": 1, "other": 0})):
        found = results.programs[name]["generic_copies"]
        require(found == copies, f"{name} has other copies of the generic function: {found}")
    return {"scope": "finite comparison with rustc, and no theorem about an executable",
            "sources_sha256": {it.name: llvm.digest(it) for it in sorted(EXAMPLE.iterdir())},
            "library_root_sha256": {name: llvm.digest(it) for name, it in below_.items()},
            "combinations": {"refused": dict(sorted(refusals.items())),
                             "approved": [title(*it) for it in approved]},
            "expected": expected, "programs": results.programs, "verdicts": proved, "refused": refused,
            "file_left_without_room_for_stubs": rattle.leftovers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("--library", type=Path, default=cross.ROOT / "library",
                        help="matching Rattle source library, default rattle/library")
    parser.add_argument("--logic", type=Path, required=True, help="the kit's logic folder, with its hashes")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("-o", "--output", type=Path, required=True, help="new directory")
    args = parser.parse_args()
    try:
        report = check(args.compiler, args.library, args.logic, args.output.absolute(), args.threads)
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"modes: {error}\n")
    print(f"PASS {len(report['programs'])} programs and {len(report['verdicts']['programs'])} verdicts, "
          f"{len(report['refused'])} real inputs refused")


if __name__ == "__main__":
    main()
