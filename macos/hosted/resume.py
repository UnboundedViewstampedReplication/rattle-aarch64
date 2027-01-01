#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stop a full compiler build twice, resume it, then edit a source. Compare each result with a clean build."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

import generations as g
from generations import MAC, REPORT, require

REPO = MAC.parent
PROGRESS = re.compile(r"(\d+)/\d+ crates, (\d+) from checkpoints\n")
# An error message of the `resolve` crate, so that the edit also shows when the finished compiler runs.
EDITED = "compiler/resolve/src/error.rt"
OLD, NEW = "nothing named `{name}` is in scope", "nothing called `{name}` is in scope"
WRONG = "pub fn main() {\n    absent();\n}\n"


def run_until(command, log, stop=None, how=None):
    """Run a build in its own process group. Once `stop` crates are done, signal it.

    SIGINT goes to the build alone, which lets the compilers that it started finish their crates.
    SIGKILL goes to the whole group, as if the power failed.
    """
    done = reused = 0
    stopped = False
    with log.open("w") as out, subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            start_new_session=True,
            # A shell's background job ignores SIGINT, and so would the build.
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL)) as process:
        for line in process.stdout:
            out.write(line)
            out.flush()
            if match := PROGRESS.fullmatch(line):
                done, reused = map(int, match.groups())
                if stop and done >= stop and not stopped:
                    stopped = True
                    if how == signal.SIGKILL:
                        os.killpg(process.pid, how)
                    else:
                        process.send_signal(how)
    require(stopped == bool(stop), f"the build ended before it could be stopped, see {log}")
    require(process.returncode == (-how if stop else 0), f"exit status {process.returncode}, see {log}")
    return {"done": done, "reused": reused}


def crates(objects):
    """The complete crates in an attempt's folder, and those that it was in the middle of."""
    kinds = {}
    for path in objects.iterdir():
        # Neither a checkpoint that wasn't published nor an empty file is a product.
        if path.suffix[1:] in g.native.build.KINDS and path.stat().st_size:
            kinds.setdefault(path.stem, set()).add(path.suffix[1:])
    whole = {name for name, found in kinds.items() if len(found) == len(g.native.build.KINDS)}
    return whole, kinds.keys() - whole


def affected(units, before, after):
    """The crates with a changed, new or missing file, and all that depend on them. Doesn't use the keys."""
    changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    result = set()
    for unit in units:
        folder = Path(unit["source"]).parent
        if result & set(unit["deps"]) or any(folder in Path(name).parents for name in changed):
            result.add(unit["name"])
    return result


def damage(kept):
    """Change one byte in the middle of one checkpoint."""
    path = min(kept.iterdir())
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.write_bytes(data)


def edited_copy(work):
    """A copy of this checkout with one changed message. It shares unchanged blocks on APFS."""
    repo = work / "checkout"
    repo.mkdir()
    for name in ("rattle", "macos"):
        subprocess.run(["/bin/cp", "-Rc", REPO / name, repo / name], check=True)
    (repo / "antt").symlink_to(REPO / "antt", target_is_directory=True)
    path = repo / "rattle" / EDITED
    text = path.read_text()
    require(text.count(OLD) == 1 and not path.is_symlink(), f"{EDITED} has another message now")
    path.write_text(text.replace(OLD, NEW))
    return repo


def message(root, work):
    """What the generation's own compiler says about a name that doesn't exist."""
    source = work / "wrong.rt"
    source.write_text(WRONG)
    command = [root / "rattle", "build", "--unproved", "--library-crates", g.native.build.LIBS,
               "--crate-name", "app", "--output", work / "wrong"]
    for name, needs in g.macho.cross.LIBRARY.items():
        command.append(name + "=" + ",".join([str(REPO / "rattle/library" / name / "src/lib.rt"), *needs]))
    result = subprocess.run([*command, f"app={source},core,std"], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=1800)
    require(result.returncode != 0 and not (work / "wrong").exists(), "the wrong program compiled")
    return [text for text in (OLD, NEW) if text.format(name="absent") in result.stderr]


class Trial:
    def __init__(self, args, work):
        self.args, self.work, self.kept = args, work, work / "kept"
        self.results = {}

    def build(self, name, repo=REPO, source_id=None, checkpoints=True, **stop):
        args = self.args
        folder = self.work / name
        folder.mkdir()
        root = folder / "generation"
        command = [sys.executable, "-B", repo / "macos/hosted/generations.py", "build", args.compiler, args.bundle,
                   root, "--cli-sha256", args.cli_sha256, "--manifest-sha256", args.manifest_sha256,
                   "--source-id", source_id or args.source_id, "--refresh-source-id", "--jobs", str(args.jobs)]
        if args.library:
            command += ["--library", args.library, "--library-sha256", args.library_sha256,
                        "--shims", args.shims, "--shims-sha256", args.shims_sha256]
        if checkpoints:
            command += ["--checkpoints", self.kept]
        start = time.monotonic()
        result = run_until(command, self.work / f"{name}.log", **stop)
        result["seconds"] = round(time.monotonic() - start)
        self.results[name] = result
        report = json.loads((root / REPORT).read_text())
        require(report["status"] == ("incomplete" if stop else "complete"), "wrong status in the report")
        print(name, result, flush=True)
        return root, report

    def stopped(self, name, stop, how):
        before = len(list(self.kept.iterdir())) if self.kept.exists() else 0
        root, report = self.build(name, stop=stop, how=how)
        whole, partial = crates(root / "objects")
        kept = len(list(self.kept.iterdir()))
        result = self.results[name]
        # Another order can leave a kept crate for after the stop, so not all need to be back yet.
        require(not (root / "rattle").exists() and result["reused"] <= before
                and before < kept < len(report["units"]), "the stopped build has unexpected files")
        # A killed build may have finished a crate's files without keeping them, but not the reverse.
        fresh, written = kept - before, len(whole) - result["reused"]
        require(fresh == written if how == signal.SIGINT else fresh <= written, "incomplete checkpoints")
        require(how != signal.SIGINT or not partial, "an interrupted build left part of a crate")
        result.update(signal=signal.Signals(how).name, kept=kept, partial=len(partial))
        shutil.rmtree(root.parent)

    def compare(self, clean, resumed):
        result = g.compare(clean, resumed, same_seed=True)
        return {key: result[key] for key in ("status", "files", "compiler_id", "seed_sha256", "signed_sha256")}

    def run(self):
        clean, report = self.build("clean", checkpoints=False)
        require(report["reused"] == [] and not self.kept.exists(), "the clean build used checkpoints")
        self.stopped("interrupted", self.args.stop[0], signal.SIGINT)
        self.stopped("killed", self.args.stop[1], signal.SIGKILL)
        kept = len(list(self.kept.iterdir()))
        damage(self.kept)
        resumed, again = self.build("resumed")
        require(len(again["reused"]) == kept - 1, "a damaged checkpoint was used, or a good one wasn't")
        self.results["resumed"]["damaged"] = 1
        same = self.compare(clean, resumed)
        shutil.rmtree(resumed.parent)

        repo = edited_copy(self.work)
        files = report["sources"] | {EDITED: g.checksum(repo / "rattle" / EDITED)}
        identity = g.capture.compiler_id(report["units"], files)
        second, other = self.build("edited-clean", repo, identity, checkpoints=False)
        changed, again = self.build("edited-resumed", repo, identity)
        names = {unit["name"] for unit in report["units"]}
        rebuilt = names - set(again["reused"])
        expected = affected(report["units"], report["sources"], other["sources"])
        require(rebuilt == expected and {"resolve", "compiler_source", "rattle"} <= rebuilt,
                f"rebuilt {sorted(rebuilt)}, expected {sorted(expected)}")
        edited = self.compare(second, changed)
        # A stale crate would have shown: the clean builds differ in it and in the compiler.
        differ = sorted(name for name in names if report["outputs"][f"objects/{name}.object"]
                        != other["outputs"][f"objects/{name}.object"])
        require("resolve" in differ and set(differ) <= rebuilt
                and edited["signed_sha256"] != same["signed_sha256"], "the edit changed no product")
        says = {"clean": message(clean, self.work), "edited-resumed": message(changed, self.work)}
        require(says == {"clean": [OLD], "edited-resumed": [NEW]}, f"unexpected messages {says}")
        return {"status": "passed", "proved": False, "crates": len(names), "jobs": self.args.jobs,
                "builds": self.results, "resumed_equals_clean": same, "edited_equals_clean": edited,
                "edit": {"file": EDITED, "rebuilt": sorted(rebuilt), "objects_that_differ": differ},
                "tools": report["tools"], "rust": report["rust"]["mode"],
                "scripts": {name: report["host"]["macos/hosted/" + name] for name in ("generations.py",)}
                | {"resume.py": g.checksum(Path(__file__))}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("work", type=Path, help="new folder for the builds, on APFS with 6 GB free")
    for name in ("cli-sha256", "manifest-sha256", "source-id"):
        parser.add_argument("--" + name, required=True)
    for name in ("library", "shims"):
        parser.add_argument("--" + name, type=Path)
        parser.add_argument(f"--{name}-sha256")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--stop", type=int, nargs=2, default=(60, 130), metavar="CRATES",
                        help="how many crates are done when the first and second attempt are stopped")
    parser.add_argument("-o", "--output", type=Path, help="also write the result to this file")
    args = parser.parse_args()
    for name in ("compiler", "bundle", "library", "shims"):
        if path := getattr(args, name):
            setattr(args, name, path.resolve(strict=True))
    args.work.mkdir(parents=True)
    result = json.dumps(Trial(args, args.work.resolve()).run(), indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(result)
    print(result, end="")


if __name__ == "__main__":
    main()
