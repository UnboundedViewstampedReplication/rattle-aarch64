# SPDX-License-Identifier: Apache-2.0
"""Native checks following the release's bazel/proofs.bzl dependency graph."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import os
from pathlib import Path
import re
import subprocess
import sys

import cross
from proof_cache import Cache, NotProved

# The upstream library rules limit proof selection, never a project crate.
# In particular, a verdict rejects a use that the sliced theorem left out.
OMITTED = {
    "core": ("any-outline-unproved", "mem-unproved", "object-unproved",
             "slice-disjoint-unproved"),
    "alloc": ("alloc-unproved", "object-unproved", "vec-unproved"),
    "std": ("error-unproved", "object-unproved", "rc-object-counts-unproved",
            "string-unproved", "sync-arc-object-counts-unproved"),
}


# What the second verdict is given for each kind of code.
LEVELS = {"baseline": ("--baseline",), "quick": (), "o3": ("-O3", "--whole-program")}
# The compiler says this after every verdict that writes an executable.
ALWAYS = "note: the theorem covers"
# The MIR that the second verdict's code generator was given.
TRANSFORMED = "transformed.mir"


def writes_transformed(compiler):
    """Whether this compiler can say which MIR a verdict made its executable of."""
    help_text = subprocess.run([compiler, "--help"], capture_output=True, stdin=subprocess.DEVNULL)
    return b"--transformed" in help_text.stdout


def pairs(flag, names):
    return [word for name in names for word in (flag, name)]


def antt_files(root):
    """Enumerate a proof tree without silently skipping inaccessible inputs."""
    if root.is_symlink():
        raise ValueError(f"symlink in proof tree: {root}")
    try:
        children = sorted(root.iterdir())
    except FileNotFoundError:
        return
    for path in children:
        if path.is_symlink():
            raise ValueError(f"symlink in proof tree: {path}")
        if path.is_dir():
            yield from antt_files(path)
        elif path.suffix == ".antt":
            if not path.is_file() or "=" in path.name:
                raise ValueError(f"invalid AnTT input: {path}")
            yield path


def proof_files(folder):
    # Match the logical file names in rattle/bazel/proofs.bzl. Keep the
    # actual paths in the command so diagnostics point to the user's files.
    specs, proofs = {}, {}
    for part in ("specs", "lemmas", "proofs"):
        root = folder / part
        for path in antt_files(root):
            name = path.relative_to(root).as_posix()
            if "=" in name:
                raise ValueError(f"invalid AnTT module path: {path}")
            if part == "proofs":
                proofs[name] = path
                if name == "Impls.antt" or name.startswith("Impls/"):
                    specs["../proofs/" + name] = path
            else:
                if part == "lemmas":
                    name = "Lemmas/" + name
                if name in specs:
                    raise ValueError(f"duplicate specification {specs[name]} and {path}")
                specs[name] = path
    return specs, proofs


def project_files(crates):
    projects, owners = {}, {}
    for name, source, _ in crates:
        if name in cross.LIBRARY:
            continue
        folder = source.parent
        if folder.name == "src":
            folder = folder.parent
        specs, proofs = proof_files(folder)
        if specs or proofs:
            if folder in owners:
                raise ValueError(f"{owners[folder]} and {name} share proof files in {folder}. "
                                 "Put each crate in its own directory.")
            owners[folder] = name
            projects[name] = (specs, proofs)
    return projects


def antt(flag, files):
    return pairs(flag, [f"{name}={path}" for name, path in sorted(files.items())])


def policy(folder):
    text = (folder / "BUILD.bazel").read_text(encoding="utf-8")
    omitted = tuple(re.findall(r'"([a-z-]+-unproved)"', text))
    if "sliced = True" not in text or omitted != OMITTED.get(folder.name, ()):
        raise ValueError(f"{folder.name}: library proof selection differs from the release")
    if omitted:
        print(f"{folder.name} excluded modules: {', '.join(omitted)}",
              file=sys.stderr, flush=True)
    depth = re.search(r"needs_type_depth = ([0-9]+)", text)
    limit = ["--max-type-depth", depth[1]] if depth else []
    return limit, ["--sliced", *pairs("--unproved-module", omitted)]


def worker_limit(text):
    if not re.fullmatch(r"[1-9][0-9]?", text):
        raise ValueError(f"RATTLE_PROOF_JOBS must be a number from 1 to 99, not {text!r}")
    return int(text)


def schedule(units, jobs, check):
    """Check each crate once all crates below it have passed, at most `jobs` at a time.

    With one job the order is that of the list. After a failure no other crate starts: those that
    run are waited for, and the first failure is raised."""
    waiting, passed, running, failure = list(units), set(), {}, None
    with ThreadPoolExecutor(jobs) as pool:
        while True:
            for unit in list(waiting):
                name, deps = unit[0], unit[2]
                if failure is None and len(running) < jobs and passed.issuperset(deps):
                    waiting.remove(unit)
                    running[pool.submit(check, *unit)] = name
            if not running:
                break
            for done in wait(running, return_when=FIRST_COMPLETED).done:
                name = running.pop(done)
                if done.exception() is None:
                    passed.add(name)
                else:
                    failure = failure or done.exception()
    if failure is not None:
        raise failure
    if waiting:
        raise ValueError(f"{waiting[0][0]}: a crate below it is not in the list")


def verify(compiler, share, crates, work, *, fixture=False, projects=None, cache=None,
           executable=None, library=False, level="baseline", strict=False, notes=None, jobs=None,
           assuming=None, settings=None, reuse_only=False):
    # A library has no program: each of its crates is checked, and no verdict makes a MIR.
    # Without a cache directory every step runs. The verdict is never cached.
    # With `executable`, a second run of the same verdict writes the compiler's
    # own AArch64 program there, at `level`, and adds its notes to `notes`. A
    # `strict` build fails instead of retrying with less.
    # `jobs` crates that need nothing of each other are checked at once,
    # RATTLE_PROOF_JOBS of them if it is not given, and one by default.
    jobs = jobs or worker_limit(os.environ.get("RATTLE_PROOF_JOBS", "1"))
    def command(action, name, output, *args):
        cmd = [action, "--crate-name", name, "--threads", "5",
               "--output", output, "--library-crates", ",".join(n for n, _, _ in crates if n in cross.LIBRARY)]
        return [compiler, *map(local, [*cmd, *args])]

    # The compiler writes the paths it read into its outputs. It gets the kit's files by a
    # name within the work folder, so that a record holds wherever the kit is installed.
    kit = work / "kit"
    kit.symlink_to(share.resolve(), target_is_directory=True)

    def local(word):
        return str(word).replace(f"{share}{os.sep}", "kit/")

    def run(commands):
        for cmd in commands:
            action, name = cmd[1], cmd[3]
            print(f"Rattle {action} {name}", file=sys.stderr, flush=True)
            subprocess.run(cmd, cwd=work, check=True, stdin=subprocess.DEVNULL)
            if not (work / cmd[7]).exists():
                raise ValueError(f"missing compiler output for {name} {action}")

    def step(*args):
        run([command(*args)])

    if cache is not None:
        cache = Cache(cache, Path(compiler), share, work, reuse_only=reuse_only)

    if projects is None:
        projects = project_files(crates)
    logic = share / "logic"
    pins = logic / "hashes"
    options = ["--logic-hashes", pins]
    for line in pins.read_text(encoding="utf-8").splitlines():
        name = line.split()[0]
        options.extend(["--logic", f"{name}={logic / name}"])
    main = crates[-1][0]
    if cache is None:
        if reuse_only:
            raise NotProved("logic")
        step("logic", main, "checked", *options)
    else:
        cache.logic(command("logic", main, "checked", *options), work / "checked", run)
    options.extend(["--checked-logic", "checked"])
    trees = {}
    linked = []
    units = []
    for name, source, deps in crates:
        standard = name in cross.LIBRARY and not fixture
        shared = library or name != main
        below = set(deps)
        for dep in deps:
            below.update(trees[dep])
        trees[name] = below
        faces = pairs("--interface", [d + ".interface" for d in deps])
        codegen = pairs("--codegen-interface", [d + ".rtc" for d in deps])
        steps, record = [], None
        if shared:
            steps.append(command("interface", name, name + ".interface", source, *faces,
                                 *codegen, "--codegen-output", name + ".rtc"))
        # The standard library's indirect contracts must also be present.
        read = [d for d in cross.LIBRARY if d in below] + list(deps)
        inputs = [*faces, *codegen, *options,
                  *pairs("--contracts", [d + ".contracts" for d in dict.fromkeys(read)])]
        limit, selection = [], []
        if standard:
            root = share / "library" / name
            record = root / "BUILD.bazel"
            limit, selection = policy(root)
            specs, proofs = proof_files(root)
        else:
            specs, proofs = projects.get(name, ({}, {}))
            if not proofs:
                proofs = {"Lib.antt": share / "host/Lib.antt"}
        if shared:
            steps.append(command("contracts", name, name + ".contracts", source, *inputs,
                                 *antt("--antt", specs), *limit))
            inputs.extend(["--contracts", name + ".contracts"])
        else:
            # The program has no separate contracts step.
            inputs.extend(antt("--spec", specs))
        steps.append(command("theorem", name, name + ".theorem", source, *inputs,
                             *antt("--antt", proofs), *selection, *limit))
        if shared:
            contracts = [d + ".contracts" for d in trees if d in below]
            steps.append(command("typing", name, name + ".typing", name + ".theorem", *options,
                                 *pairs("--contracts", contracts),
                                 *(["--sliced"] if standard else [])))
        units.append((name, source, deps, shared, steps, record))
        linked.append(name + (".typing" if shared and not standard else ".theorem"))

    def check(name, source, deps, shared, steps, record):
        if shared and cache is not None:
            cache.dependency(name, local(source), deps, steps, record, run)
        else:
            run(steps)

    schedule(units, jobs, check)
    if library:
        if cache is not None:
            cache.publish()
            cache.summary()
        return None
    # With `assuming`, the program declares C functions and its verdict takes their contracts as
    # axioms: the options name them and say what to link with. It writes `assuming.out`.
    if assuming is not None:
        step("verdict", main, "assuming.out", *options, *assuming, *linked)
        if cache is not None:
            cache.publish()
            cache.summary()
        return work / "assuming.out"
    step("verdict", main, "program.mir", *options, "--mir", *linked)
    path = work / "program.mir"
    if path.is_symlink() or not path.is_file():
        raise ValueError("the proof verdict wrote no regular MIR file")
    mir = path.read_bytes()
    if not mir:
        raise ValueError("the proof verdict wrote no MIR")
    if executable is not None:
        flags = list(LEVELS[level])
        if level != "baseline":
            # The generators take the hints that a normal build gives them.
            for name, source, deps in crates:
                step("bodies", name, name + ".bodies", source,
                     *pairs("--interface", [d + ".interface" for d in deps]),
                     *pairs("--codegen-interface", [d + ".rtc" for d in deps]))
                flags.extend(["--bodies", name + ".bodies"])
            flags.extend(["--notes", *(["--no-fallback"] if strict else [])])
            if writes_transformed(compiler):
                flags.extend(["--transformed", TRANSFORMED])
        if settings is not None:
            # What the level selects, not the hints that each build hands the generator.
            settings.extend(LEVELS[level])
        cmd = command("verdict", main, executable, *options, *flags, *linked)
        print(f"Rattle verdict {main}, {level}", file=sys.stderr, flush=True)
        result = subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                text=True, errors="replace")
        sys.stderr.write(result.stderr)
        if result.returncode or not (work / executable).exists():
            raise subprocess.CalledProcessError(result.returncode or 1, cmd)
        if notes is not None:
            # Each other note names something that got less than the level asks.
            notes.extend(line.removeprefix("note: ") for line in result.stderr.splitlines()
                         if line.startswith("note: ") and not line.startswith(ALWAYS))
    if cache is not None:
        cache.publish()
        cache.summary()
    return mir
