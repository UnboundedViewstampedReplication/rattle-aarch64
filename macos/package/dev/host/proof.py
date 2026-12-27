# SPDX-License-Identifier: Apache-2.0
"""Fresh native checks following the release's bazel/proofs.bzl dependency graph."""
from pathlib import Path
import re
import subprocess
import sys

import cross

# The upstream library rules limit proof selection, never a project crate.
# In particular, a verdict rejects a use that the sliced theorem left out.
OMITTED = {
    "core": ("any-outline-unproved", "mem-unproved", "object-unproved",
             "slice-disjoint-unproved"),
    "alloc": ("alloc-unproved", "object-unproved", "vec-unproved"),
    "std": ("error-unproved", "object-unproved", "rc-object-counts-unproved",
            "string-unproved", "sync-arc-object-counts-unproved"),
}


def pairs(flag, names):
    return [word for name in names for word in (flag, name)]


def antt(folder, part):
    root = folder / part
    names = {path.relative_to(root).as_posix(): path
             for path in root.rglob("*.antt")}
    if part == "specs":
        for path in (folder / "proofs").rglob("*.antt"):
            if path.relative_to(folder / "proofs").parts[0] in ("Impls", "Impls.antt"):
                names["../" + path.relative_to(folder).as_posix()] = path
    return pairs("--antt", [f"{n}={path}" for n, path in sorted(names.items())])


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


def verify(compiler, share, crates, work, *, fixture=False):
    # All caches are initially absent. Never load a pre-existing user cache.
    def step(action, name, output, *args):
        print(f"Rattle {action} {name}", file=sys.stderr, flush=True)
        cmd = [compiler, action, "--crate-name", name, "--threads", "5",
               "--output", output, "--library-crates", ",".join(n for n, _, _ in crates if n in cross.LIBRARY)]
        subprocess.run([*cmd, *args], cwd=work, check=True, stdin=subprocess.DEVNULL)
        if not (work / output).exists():
            raise ValueError(f"missing compiler output for {name} {action}")

    logic = share / "logic"
    pins = logic / "hashes"
    options = ["--logic-hashes", pins]
    for line in pins.read_text(encoding="utf-8").splitlines():
        name = line.split()[0]
        options.extend(["--logic", f"{name}={logic / name}"])
    main = crates[-1][0]
    step("logic", main, "checked", *options)
    options.extend(["--checked-logic", "checked"])
    trees = {}
    linked = []
    for name, source, deps in crates:
        standard = name in cross.LIBRARY and not fixture
        shared = name != main
        below = set(deps)
        for dep in deps:
            below.update(trees[dep])
        trees[name] = below
        faces = pairs("--interface", [d + ".interface" for d in deps])
        codegen = pairs("--codegen-interface", [d + ".rtc" for d in deps])
        if shared:
            step("interface", name, name + ".interface", source, *faces,
                 *codegen, "--codegen-output", name + ".rtc")
        # The standard library's indirect contracts must also be present.
        read = [d for d in cross.LIBRARY if d in below] + list(deps)
        inputs = [*faces, *codegen, *options,
                  *pairs("--contracts", [d + ".contracts" for d in dict.fromkeys(read)])]
        limit, selection, specs = [], [], []
        if standard:
            root = share / "library" / name
            limit, selection = policy(root)
            specs = antt(root, "specs")
            proofs = antt(root, "proofs")
        else:
            proofs = ["--antt", f"Lib.antt={share / 'host/Lib.antt'}"]
        if shared:
            step("contracts", name, name + ".contracts", source, *inputs, *specs, *limit)
            inputs.extend(["--contracts", name + ".contracts"])
        step("theorem", name, name + ".theorem", source, *inputs, *proofs, *selection, *limit)
        if shared:
            contracts = [d + ".contracts" for d in trees if d in below]
            step("typing", name, name + ".typing", name + ".theorem",
                 *options, *pairs("--contracts", contracts), *(["--sliced"] if standard else []))
        linked.append(name + (".typing" if shared and not standard else ".theorem"))
    step("verdict", main, "program.mir", *options, "--mir", *linked)
    path = work / "program.mir"
    if path.is_symlink() or not path.is_file():
        raise ValueError("the proof verdict wrote no regular MIR file")
    mir = path.read_bytes()
    if not mir:
        raise ValueError("the proof verdict wrote no MIR")
    return mir
