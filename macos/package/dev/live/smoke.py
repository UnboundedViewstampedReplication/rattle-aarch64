#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the installed live and trace tools in a relocated, disposable prefix."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def test(root, prefix):
    path = root / "links"
    path.mkdir()
    for name in ("rattle-live", "rattle-trace"):
        (path / name).symlink_to(os.path.relpath(prefix / "bin" / name, path))
    # Do not let a checkout on PYTHONPATH provide missing modules.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["PATH"] = str(path) + os.pathsep + env["PATH"]
    env["TMPDIR"] = str(root)
    work = root / "user project"
    work.mkdir()

    def run(*cmd, error=None):
        out = subprocess.run(cmd, check=False, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, cwd=work, env=env, timeout=360)
        if error is not None:
            check(out.returncode != 0 and error in out.stderr, (cmd, out))
        else:
            check(out.returncode == 0, (cmd, out))
        return out.stdout.strip()

    def live(*args):
        return json.loads(run("rattle-live", *args).splitlines()[-1])

    def trace(*args):
        return json.loads(run("rattle-trace", *args))

    def state(expected):
        result = live("status", "--show-state")
        check(result["state"] == expected, (expected, result))
        return result

    check("--installed" in run("rattle-live", "--help"), "missing live help")
    check("element" in run("rattle-trace", "--help"), "missing trace help")
    check(Path(run("rattle-live", "--prefix")) == prefix, "incorrect installation prefix")
    live("new", "counter")
    startup = subprocess.run(["rattle-live", "--check-click", "win"], cwd=work / "counter",
                             env=env, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=360)
    check(startup.returncode == 0, startup)
    output = json.loads(startup.stdout)
    events = [json.loads(row)["event"] for row in startup.stderr.splitlines() if row.startswith("{")]
    check(events == ["building", "activated", "stopped"] and output["state"] == 10 and
          output["selected"] == '"win" => score.saturating_add(AWARD),', startup)
    print("PASS single-command watcher and AppKit startup, click and shutdown", flush=True)

    live("new", "game")
    src = work / "game/main.rt"
    original = src.read_text()
    selection = trace("source", src, "main")
    check(selection["source"] == str(src) and selection["text"].startswith("fn main()")
          and selection["text"] == original[original.index("fn main()"):].strip(), selection)
    run("rattle-trace", "source", src, "missing", error="no unique")
    print("PASS relocated commands, help and exact Rattle declaration", flush=True)

    def click(command, active, expected):
        item = json.loads(run(command, "app", src, "--check-click", "win"))
        branch = src.read_text().splitlines()[item["line"] - 1].strip()
        actual = '"win" => score.saturating_add(AWARD + 1),' if isinstance(expected, list) else (
            '"win" => score.saturating_add(AWARD),')
        check(item["selected"] == branch == actual and
              item["source"] == str(src) and item["function"] == "main" and
              item["source_sha256"] == hashlib.sha256(src.read_bytes()).hexdigest() and
              item["digest"] == active["source"] and item["version"] == active["version"] and
              item["state"] == expected and item["score_label"].split() == [
                  "Score", str(expected[0] if isinstance(expected, list) else expected)], item)

    log = work / "watch.jsonl"
    offset = 0

    def wait(kind):
        nonlocal offset
        deadline = time.monotonic() + 300
        while proc.poll() is None and time.monotonic() < deadline:
            for row in log.read_bytes()[offset:].splitlines(keepends=True):
                if not row.endswith(b"\n"):
                    break
                offset += len(row)
                event = json.loads(row)
                if event["event"] == kind:
                    return event
                check(event["event"] == "building", event)
            time.sleep(0.1)
        raise ValueError("watch failed or timed out: " + log.read_text())

    def edit(text):
        candidate = work / "candidate"
        candidate.write_text(text)
        candidate.replace(src)

    with log.open("wb") as stream:
        proc = subprocess.Popen(["rattle-live", "watch", "--installed", "--interval", "0.12", src],
                                cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=stream)
        try:
            first = wait("activated")
            state(0)
            click("rattle-live", first, 10)
            before = state(10)
            edit(original + "\n{\n")
            check("build failed" in wait("rejected")["error"], log.read_text())
            run("rattle-trace", "app", src, "--check-click", "win",
                error="source differs from the active build")
            check(state(10) == before, "a rejected edit changed the active revision")
            revised = original.replace("u64 = 10;", "u64 = 19;").replace(
                'println!("{next}");', 'println!("[{next}]");').replace(
                "saturating_add(AWARD)", "saturating_add(AWARD + 1)").replace(
                "fn main()", '// 🎯 "win" => score.saturating_add(AWARD + 1),\nfn main()')
            edit(revised)
            second = wait("activated")
            check(first["source"] != second["source"] and
                  second["previous"] == first["version"], second)
            state([10])
            click("rattle-trace", second, [30])
            state([30])
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    check(proc.returncode == 130, f"watch exit {proc.returncode}")
    check(live("undo")["version"] == first["version"], "incorrect rollback target")
    state(30)
    # Rollback reactivates the saved code. Restore its source explicitly.
    run("rattle-live", "app", src, "--check-click", "win",
        error="source differs from the active build")
    edit(original)
    click("rattle-live", first, 40)
    state(40)
    print("PASS AppKit Win clicks, matching selected Rattle branches, stale action refusal", flush=True)
    check([e["event"] for e in live("trace")["events"]] ==
          ["activated", "applied", "activated", "applied", "undone", "applied"],
          "wrong activation history")
    print("PASS native watch, rejected edit, migration 10 to [10], rollback [30] to 30, win 40",
          flush=True)

    live("new", "--llvm", "step")
    alt = ("--session", "counter")
    live(*alt, "build", "--llvm", "step/main.rt")
    live(*alt, "send", "step")
    check(live(*alt, "status", "--show-state")["state"] == 10, "LLVM step")
    state(40)
    print("PASS LLVM counter in a separate session", flush=True)

    sample = Path(run("rattle-trace", "--sample"))
    check(sample == prefix / "share/rattle/macos/trace/score.c", sample)
    source = work / "sample.c"
    shutil.copyfile(sample, source)
    info = trace("build", source, "first")
    record = trace("record", "first", "run.json", "7")
    frame = trace("element", "first", "run.json", "award")
    check(record["count"] == 4 and frame["source"] == str(source) and
          frame["build"] == info["program_sha256"] and frame["function"] == "main" and
          'RAT_ELEMENT("award")' in source.read_text().splitlines()[frame["line"] - 1], frame)
    check(trace("pc", "first", record["first_pc"], "--slide", record["slide"]) == frame, frame)
    trace("page", "first", "run.json", "browse.html")
    check('href="#site0">award</a>' in (work / "browse.html").read_text(), "missing page link")
    source.write_text(source.read_text().replace("3 * level", "4 * level"))
    run("rattle-trace", "element", "first", "run.json", "award", error="stale source")
    trace("build", source, "second")
    trace("record", "second", "other.json", "7")
    diff = trace("diff", "run.json", "other.json")
    check((diff["first"], diff["left"]["function"], diff["left"]["value"],
           diff["right"]["value"]) == (3, "bonus", 21, 28), diff)
    print("PASS native C probe, source marker and PC, HTML, stale source rejection, event 3 changed 21 to 28")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("prefix", type=Path)
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source = args.prefix.resolve(strict=True)
        check(source not in root.parents, "choose a temporary folder outside PREFIX")
        copy = root / "before"
        shutil.copytree(source, copy, symlinks=True)
        target = root / "relocated installation"
        copy.rename(target)
        test(root, target)
