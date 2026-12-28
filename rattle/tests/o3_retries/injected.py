#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fail the first tries of a verified O3 build and check what each retry leaves.

It copies this Bazel workspace to a new folder, builds its compiler and with that
the sample's verdict, and then rebuilds the compiler so that its first N tries fail
at the link. Each such compiler reruns the sample's own verdict action, and says
that it is the first one, whose library proofs it reads. The checkout isn't changed.

    python3 tests/o3_retries/injected.py NEW_FOLDER [BAZEL_OPTION]...
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = "//tests/o3_retries:sample"
COMPILER = "//compiler/cli/rattle"
# An AArch64 build compiles the second of these in place of the first.
LOOPS = ("compiler/backend/build/src/lib.rt", "compiler/backend/aarch64/build/src/lib.rt")
# Where a compiler gets the version that it writes into its files.
HASHED = "compiler/cli/BUILD.bazel"
HASH = 'cmd = "$(location //bazel:hash_sources.sh) $(SRCS) > $@"'
TRY = "match run_stages(program, &mut config, &outgrown, workers, pool) {"
FAILING = """match if retries.len() < %d {
            Err(BuildError::Link(link::Error::Undefined(base::Name::new("injected"))))
        } else {
            run_stages(program, &mut config, &outgrown, workers, pool)
        } {"""
# What the compiler notes for each try that failed, in the order in which O3 gives up.
NOTES = ("unused statics keep their bytes", "atomic operations stay atomic",
         "nothing is specialized or inlined")


def run(cwd, *command):
    return subprocess.run([str(c) for c in command], cwd=cwd, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)


def bazel(tree, options, command, *words):
    result = run(tree, "bazel", command, *options, *words)
    if result.returncode:
        raise ValueError(f"bazel {command} failed:\n{result.stderr[-4000:]}")
    return result.stdout


def inject(tree, originals, count):
    for name, text in originals.items():
        if text.count(TRY) != 1:
            raise ValueError(f"the retry loop of {name} has changed")
        (tree / name).write_text(text.replace(TRY, FAILING % count), encoding="utf-8")


def main(argv):
    if not argv:
        raise ValueError("name a new folder for the copy")
    tree, options = Path(argv[0]).resolve(), argv[1:]
    shutil.copytree(ROOT, tree, symlinks=True, ignore=shutil.ignore_patterns("bazel-*", ".git"))
    originals = {name: (tree / name).read_text(encoding="utf-8") for name in LOOPS}
    bazel(tree, options, "build", COMPILER, "//compiler/cli:source_hash")
    built = tree / "bazel-bin/compiler/cli"
    version = (built / "source.hash").read_text(encoding="ascii").strip()
    rules = (tree / HASHED).read_text(encoding="utf-8")
    if not version.isalnum() or rules.count(HASH) != 1:
        raise ValueError("the rule for the compiler's version has changed")
    (tree / HASHED).write_text(rules.replace(HASH, f'cmd = "echo {version} > $@"'),
                               encoding="utf-8")
    shutil.copyfile(built / "rattle/rattle", tree / "build/next")
    (tree / "build/next").chmod(0o755)
    (tree / "build/next").replace(tree / "build/rattle")
    bazel(tree, options, "build", SAMPLE)
    actions = json.loads(bazel(tree, options, "aquery", f'mnemonic("RattleVerdict", {SAMPLE})',
                               "--output=jsonproto", "--include_param_files"))["actions"]
    if len(actions) != 1:
        raise ValueError(f"expected one verdict action, found {len(actions)}")
    words = actions[0]["arguments"]
    if "--no-fallback" in words or "-O3" not in words:
        raise ValueError(f"not a verdict at O3 that may retry: {words}")
    execroot = Path(bazel(tree, options, "info", "execution_root").strip())

    def verdict(name, *more):
        compiler = bazel(tree, options, "cquery", COMPILER, "--output=files").split()[0]
        output = tree / name
        command = [execroot / compiler, *words[1:], *more]
        command[command.index("--output") + 1] = output
        return run(execroot, *command), output

    mirs = []
    for count in range(len(NOTES) + 2):
        inject(tree, originals, count)
        bazel(tree, options, "build", COMPILER)
        mir = tree / f"try-{count}.mir"
        result, output = verdict(f"try-{count}", "--transformed", mir)
        if count <= len(NOTES):
            if result.returncode or not output.is_file():
                raise ValueError(f"{count} failed tries: no verdict\n{result.stderr[-4000:]}")
            noted = [note for note in NOTES if note in result.stderr]
            if noted != list(NOTES[:count]):
                raise ValueError(f"{count} failed tries: noted {noted}\n{result.stderr[-4000:]}")
            ran = run(tree, output)
            if ran.returncode or ran.stdout != "42\n":
                raise ValueError(f"{count} failed tries: wrong output {ran.stdout!r}")
            print(f"{count} failed: verdict, try {count + 1} supplied the objects, output 42")
            mirs.append(mir.read_bytes())
            print(f"  transformed MIR {hashlib.sha256(mirs[-1]).hexdigest()}")
            # With no rewrites left, the generator is given another MIR than on the first try.
            if count == len(NOTES) and mirs[-1] == mirs[0]:
                raise ValueError("the transformed MIR isn't that of the try that succeeded")
        else:
            if not result.returncode or output.exists() or mir.exists():
                raise ValueError("every try failed, and there is still an executable")
            print(f"{count} failed: refused, no executable")
        if count == 1:
            result, output = verdict("no-fallback", "--no-fallback")
            if not result.returncode or output.exists() or "`--no-fallback`" not in result.stderr:
                raise ValueError(f"--no-fallback didn't refuse:\n{result.stderr[-4000:]}")
            print("1 failed with --no-fallback: refused, no executable")
    print("PASS")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError) as error:
        sys.exit(f"injected: {error}")
