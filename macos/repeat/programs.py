# SPDX-License-Identifier: Apache-2.0
"""The library's own test programs that start threads, open sockets, wait for signals or wake tasks."""
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
TESTS = HERE.parents[1] / "rattle/tests"
FOLDERS = ("library", "programs")
CONCURRENT = re.compile(
    r"\bthread::(?:spawn|spawn_detached|scope|join|Builder)\b|\bspawn\(|\bWaker\b|\bSignals\b"
    r"|\b(?:Tcp(?:Listener|Stream)|UdpSocket|Unix(?:Stream|Listener|Datagram))\b")
# What a build or a run here takes from a `program_test`. One that asks for more is left out.
KNOWN = {"srcs", "root", "output", "status", "signal", "arguments", "loopback", "deps",
         "interpret", "const_eval", "optimize_too", "proved", "fallback"}
# Upstream gives these a network of their own. They bind a fixed port, so here only one runs at a time.
ALONE = {"programs/linux/options/options"}
# Ours. Each run gets its own seed.
SEEDED = {"guest": HERE / "guest.rs", "signals": HERE / "signals.rt"}


class Build(dict):
    """What a BUILD.bazel file sees: a rule that isn't named here does nothing."""

    def __missing__(self, name):
        return lambda *args, **kwargs: []


def declared(folder):
    """The programs that a folder's BUILD.bazel tests, with what it says of them."""
    found = []

    def glob(patterns, exclude=()):
        left = {path for pattern in exclude for path in folder.glob(pattern)}
        return sorted(path.relative_to(folder).as_posix() for pattern in patterns
                      for path in folder.glob(pattern) if path not in left)
    rules = Build(program_test=lambda name, **said: found.append((name, said)), glob=glob, PANICKED=132, OVERFLOWED=133)
    path = folder / "BUILD.bazel"
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), rules)  # this repository's own file
    return found


def select(tests=TESTS):
    """Every program of the library's tests that needs only `std` and names something concurrent in its code."""
    chosen = {}
    for folder in sorted(path.parent for part in FOLDERS for path in (tests / part).rglob("BUILD.bazel")):
        for name, said in declared(folder):
            if said.get("deps") != ["//library/std"] or said.keys() - KNOWN:
                continue
            roots = [folder / it for it in ([said["root"]] if "root" in said else ["src/main.rt", "src/main.rs"])]
            root, = [it for it in roots if it.is_file()]
            sources = [root] if "root" in said else sorted(root.parent.rglob("*.r[st]"))
            code = "".join(re.sub(r"//.*", "", it.read_text(encoding="utf-8")) for it in sources)
            if CONCURRENT.search(code):
                output = (folder / said["output"]).read_text(encoding="utf-8") if "output" in said else ""
                chosen[f"{folder.relative_to(tests).as_posix()}/{name}"] = {
                    "root": root, "status": said.get("status", 0), "output": output,
                    "arguments": said.get("arguments", []), "signal": said.get("signal")}
    return chosen
