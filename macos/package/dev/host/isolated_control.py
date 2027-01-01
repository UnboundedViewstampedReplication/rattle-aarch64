#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check which inputs isolated.py binds and what its stages can read. It builds and proves nothing.

  python3 -B macos/package/dev/host/isolated_control.py

It works on a clone of the committed checkout with stand-ins for the seed, bundle, bridge and vendor,
and a stand-in for the two stages. The sandbox, the copy, the key and the records are the real ones.
"""
import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated


def require(ok, reason):
    if not ok:
        raise SystemExit("FAIL " + reason)


def unreadable(repo, work):
    """Every stage runs its command through `confined`, so it is what has to refuse the file."""
    out = work / "sandbox"
    (out / "in").mkdir(parents=True)
    (out / "in/kept").write_text("an input\n")
    lld = isolated.linker()

    def read(path):
        return isolated.confined(out, lld, ["/bin/cat", path], capture_output=True)

    require(read(out / "in/kept").returncode == 0, "a stage cannot read its own input")
    for excluded in (isolated.REPO / "README.md", repo / "rattle/library/core/src/lib.rt",
                     Path.home() / ".zshenv", work / "clone/LICENSE"):
        if not excluded.exists():
            continue
        result = read(excluded)
        require(result.returncode != 0 and b"not permitted" in result.stderr,
                f"a stage read {excluded.name} outside the copy")
    print("PASS stages: read the copy; refused the checkout, a clone beside it and the home folder")


class Runs:
    def __init__(self, repo, work):
        self.repo, self.work, self.count, self.proved = repo, work, 0, 0
        inputs = work / "given"
        inputs.mkdir()
        self.given = {}
        for name in ("seed", "bundle", "bridge", "shims", "vendor"):
            self.given[name] = inputs / name
            self.given[name].write_text(f"stand-in {name}\n")

    def stages(self, out, lld, jobs):
        self.proved += 1
        return {"compiler_id": "stand-in"}

    def check(self):
        self.count += 1
        before, text = self.proved, io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            record = isolated.check(self.repo, self.given, self.work / f"out{self.count}",
                                    self.work / "store")
        # Each check holds a whole copy of the inputs.
        shutil.rmtree(self.work / f"out{self.count}")
        return record["run"], self.proved != before, text.getvalue()

    def edited(self, label, path, first):
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        run, ran, _ = self.check()
        path.write_bytes(original)
        require(ran and run != first, f"an edit of {label} reused a result")
        print(f"PASS edited {label}: a new run", flush=True)

    def missing(self, label, path):
        aside = self.work / "aside"
        path.rename(aside)
        try:
            self.check()
        except ValueError as error:
            require("missing required input" in str(error), f"{label}: {error}")
            print(f"PASS missing {label}: {str(error).split(':')[0]}", flush=True)
        else:
            raise SystemExit(f"FAIL the run went on without {label}")
        finally:
            aside.rename(path)


def cloned(repo):
    """The committed checkout, its files as APFS clones of this one's, which has to be clean."""
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", isolated.REPO, repo], check=True)
    for tree in isolated.TREES:
        isolated.clone(isolated.REPO / tree, repo / tree)
    subprocess.run(["git", "-C", repo, "reset", "-q"], check=True)
    (repo / "arm64-evidence").mkdir()


def check():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        repo = work / "clone"
        cloned(repo)
        unreadable(repo, work)
        runs = Runs(repo, work)
        runs_stages = isolated.stages
        isolated.stages = runs.stages
        try:
            first, ran, _ = runs.check()
            require(ran, "the first check ran nothing")
            run, ran, text = runs.check()
            require(not ran and run == first and f"proved by run {first}" in text, "no reuse")
            print("PASS unchanged: reused, names the first run", flush=True)
            (repo / "README.md").write_text("changed\n")
            (repo / "arm64-evidence/untracked").write_text("new\n")
            (repo / "rattle/library/core/src/untracked.rt").write_text("new\n")
            run, ran, _ = runs.check()
            require(not ran and run == first, "an excluded file changed the key")
            print("PASS edited excluded and untracked files: reused", flush=True)
            for label, name in (("library", "rattle/library/core/src/lib.rt"),
                                ("logic", "rattle/logic/linux/table/model.lock"),
                                ("checker", "antt/Cargo.lock"),
                                ("compiler source", "rattle/compiler/cli/rattle/src/main.rt"),
                                ("script", "macos/package/dev/host/proof.py")):
                runs.edited(label, repo / name, first)
            runs.edited("seed", runs.given["seed"], first)
            runs.edited("vendor", runs.given["vendor"], first)
            real = isolated.image
            isolated.image = lambda lld: {**real(lld), "macos": "another build"}
            run, ran, _ = runs.check()
            isolated.image = real
            require(ran and run != first, "another macOS build reused a result")
            print("PASS another macOS build: a new run", flush=True)
            runs.missing("library file", repo / "rattle/library/core/src/lib.rt")
            runs.missing("script", repo / "macos/package/dev/host/inputs.py")
            runs.missing("seed", runs.given["seed"])
            run, ran, _ = runs.check()
            require(not ran and run == first, "the first record was lost")
            entry = next(p for p in (work / "store").iterdir() if first in p.read_text())
            entry.write_text(entry.read_text().replace('"stand-in"', '"another"'))
            run, ran, text = runs.check()
            require(ran and run != first and "Refused the stored record" in text,
                    "a changed record was reused")
            print("PASS changed record: refused, a new run", flush=True)
        finally:
            isolated.stages = runs_stages


if __name__ == "__main__":
    check()
