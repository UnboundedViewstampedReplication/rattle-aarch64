#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check what pinned.py refuses and what it says. It builds and proves nothing.

  python3 -B macos/package/dev/host/pinned_control.py

It works on a clone of the committed checkout, with a stand-in for the earlier run's binaries and
record and for the sandboxed library check.
"""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated
import pinned


def require(ok, reason):
    if not ok:
        raise SystemExit("FAIL " + reason)


def keep(store, record):
    (store / f"{record['key']}.json").write_text(
        json.dumps({"record": record, "sha256": isolated.identity(record)}))


def refused(label, expected, run):
    try:
        run()
    except ValueError as error:
        require(expected in str(error), f"{label}: {error}")
        print(f"PASS {label}: {error}", flush=True)
    else:
        raise SystemExit(f"FAIL {label} was accepted")


def check():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        repo, store, kit = work / "clone", work / "store", work / "kit"
        subprocess.run(["git", "clone", "-q", "--shared", isolated.REPO, repo], check=True)
        store.mkdir()
        for folder in ("bin", "share/rattle/logic", "share/rattle/host"):
            (kit / folder).mkdir(parents=True)
        (kit / "bin/rattle-host").write_text("stand-in compiler\n")
        (kit / "bin/antt-core").write_text("stand-in checker\n")
        logic, graph = pinned.sources(repo)
        record = {"run": "stand-in-run", "key": "0" * 64, "parts": {"logic": logic}, "graph": graph,
                  "commit": pinned.git(repo, "rev-parse", "HEAD").strip(), "modified": False,
                  "compiler": isolated.sha(kit / "bin/rattle-host"),
                  "checker": isolated.sha(kit / "bin/antt-core")}
        keep(store, record)
        pin = pinned.pin(store, record["key"])
        confined, proved = isolated.confined, []
        isolated.confined = lambda *args, **options: proved.append(args)
        count = 0

        def run(use=pin):
            nonlocal count
            count += 1
            text = io.StringIO()
            with contextlib.redirect_stdout(text):
                result = pinned.check(repo, store, use, kit, work / f"out{count}")
            return result, text.getvalue()

        try:
            changed = repo / "rattle/compiler/cli/rattle/src/main.rt"
            changed.write_bytes(changed.read_bytes() + b"\n")
            (repo / "rattle/library/core/src/lib.rt").open("a").write("\n")
            result, text = run()
            require(len(proved) == 1 and result["label"] == pinned.LABEL
                    and pinned.LABEL in text and "PROVED" not in text, "the label is missing")
            require("M\trattle/compiler/cli/rattle/src/main.rt" in result["differences"]
                    and "cli/rattle/src/main.rt" in text, "a changed compiler source isn't listed")
            require(list(store.iterdir()) == [store / f"{record['key']}.json"],
                    "a pinned check stored a run record")
            require(not (work / "out1/record.json").exists() and result["mode"] == pinned.MODE,
                    "the record can pass for a run")
            require(not any(p.is_symlink() for p in (work / "out1/kit/share/rattle/library").rglob("*")),
                    "a link was staged, which the proof driver refuses")
            print("PASS new library sources: checked, labelled, the changed compiler file listed")
            refused("a pinned check as origin", "no whole record",
                    lambda: pinned.pin(work / "out1", "pinned-check"))
            refused("an unknown run", "no whole record", lambda: pinned.pin(store, "1" * 64))
            refused("another digest in the pin", "differs from the run's record",
                    lambda: run({**pin, "compiler": "2" * 64}))
            binary = kit / "bin/antt-core"
            binary.write_text("another checker\n")
            refused("another checker binary", "is not the run's checker", run)
            binary.write_text("stand-in checker\n")
            keep(store, {**record, "modified": True})
            refused("a run of uncommitted sources", "uncommitted", run)
            keep(store, {**record, "commit": "3" * 40})
            refused("a commit outside this history", "not in this history",
                    lambda: run(pinned.pin(store, record["key"])))
            keep(store, record)
            model = repo / "rattle/logic/linux/table/model.lock"
            original = model.read_bytes()
            model.write_bytes(original + b"\n")
            refused("changed logic", "changed logic", run)
            model.write_bytes(original)
            keep(store, {**record, "graph": {**graph, "extra": []}})
            refused("another library graph", "incompatible bootstrap",
                    lambda: run(pinned.pin(store, record["key"])))
            require(len(proved) == 1, "a refused check ran the proof")
            print("PASS nothing refused reached the proof")
        finally:
            isolated.confined = confined


if __name__ == "__main__":
    check()
