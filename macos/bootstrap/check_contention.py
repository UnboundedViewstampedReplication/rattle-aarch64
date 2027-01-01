#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Interrupt two real project builds at a shared bootstrap cache key."""
from contextlib import ExitStack
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time

MAC = Path(__file__).resolve().parents[1]
# The private compiler shim holds one unfinished object before executing the compiler.
SHIM = """#!/bin/sh
if [ "$1" = object ] && [ "$5" = square ] && [ -n "${HOLD_OBJECT:-}" ]; then
    printf partial > "$7"
    touch "$HOLD_OBJECT"
    sleep 360
    exit 1
fi
exec %s "$@"
"""


def check(prefix, base):
    kit = base / "kit"
    (kit / "bin").mkdir(parents=True)
    (kit / "lib").symlink_to(prefix / "lib")
    source = prefix / "share/rattle/macos"
    target = kit / "share/rattle/macos"
    shutil.copytree(source / "bootstrap", target / "bootstrap")
    shutil.copy2(source / "cross.py", target / "cross.py")
    for name in ("rattle-mac", "rattle-native"):
        shutil.copy2(prefix / "bin" / name, kit / "bin" / name)
    compiler = kit / "bin/rattle-bootstrap"
    compiler.write_text(SHIM % shlex.quote(str(prefix / "bin/rattle-bootstrap")))
    compiler.chmod(0o700)
    for name in ("left", "right"):
        project = base / name
        project.mkdir()
        (project / "dep").mkdir()
        (project / "src").mkdir()
        for src, dst in (("square.rt", "dep/lib.rt"), ("main.rt", "src/main.rt")):
            shutil.copyfile(MAC / "package/dev/test-example" / src, project / dst)
        (project / "app.crates").write_text(
            f"square dep/lib.rt std\n{name} src/main.rt std square\n")
    shutil.copytree(prefix / "examples", base / "other")
    store = base / "store"
    ready = base / "ready"
    with ExitStack() as stack:
        def stop(child):
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()

        def run(source, output, hold=False):
            env = dict(os.environ)
            if hold:
                env["HOLD_OBJECT"] = str(ready)
            log = stack.enter_context((base / f"{output}.log").open("w"))
            child = subprocess.Popen([kit / "bin/rattle-mac", "project", base / source,
                                      "--unproved", "--store", store, "--jobs", "2",
                                      "-o", base / output], env=env, stderr=log,
                                     start_new_session=True)
            stack.callback(stop, child)
            return child

        def wait(child, test, log):
            until = time.monotonic() + 90
            while not test():
                if child.poll() is not None or time.monotonic() > until:
                    raise RuntimeError(log.read_text())
                time.sleep(0.05)

        def finish(child, output, expected):
            if child.wait(timeout=120):
                raise RuntimeError((base / f"{output}.log").read_text())
            if subprocess.check_output([base / output], timeout=10) != expected:
                raise RuntimeError(f"wrong output: {output}")

        owner = run("left/app.crates", "a", hold=True)
        wait(owner, ready.exists, base / "a.log")
        blocked = run("right/app.crates", "b")
        log = base / "b.log"
        wait(blocked, lambda: log.read_text().count("s elapsed") >= 2, log)
        if f"pid {owner.pid}," not in log.read_text():
            raise RuntimeError(log.read_text())
        print(log.read_text().strip(), flush=True)
        finish(run("other/hello.rt", "free"), "free", b"Hello from ARM64\n")
        blocked.send_signal(signal.SIGINT)
        if blocked.wait(timeout=10) != 130 or (base / "b").exists():
            raise RuntimeError("waiter did not cancel cleanly")
        retry = run("right/app.crates", "retry")
        log = base / "retry.log"
        wait(retry, lambda: "waiting for square" in log.read_text(), log)
        os.killpg(owner.pid, signal.SIGINT)
        if owner.wait(timeout=10) != 130 or (base / "a").exists():
            raise RuntimeError("partial output after interruption")
        finish(retry, "retry", b"25\n")
        finish(run("left/app.crates", "again"), "again", b"25\n")
        print("PASS unrelated project, cancelled waiter, interrupted writer and both retries")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(strict=True), Path(tmp).resolve())
