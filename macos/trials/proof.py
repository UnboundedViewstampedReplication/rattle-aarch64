#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Queue a single Rattle program for a background Linux Bazel verdict build.

The source is one self-contained .rt file or a directory with src/main.rt,
specs/, proofs/ and lemmas/. The job store must be private and trusted.
A Mac can enqueue and read results from a store shared with a Linux worker.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

# Same external rule interface as rattle/tests/outside. Do not copy the
# project's BUILD files or ask a development/unchecked target for a verdict.
BUILD = '''load("@rattle//bazel:rules.bzl", "rattle_binary")
rattle_binary(name = "program", proved = True, deps = ["@rattle//library/std"])
'''
MODULE = '''bazel_dep(name = "rattle")
local_path_override(module_name = "rattle", path = {path})
'''
FLAGS = ["--nofetch", "--repository_disable_download", "--run_validations",
         "--sandbox_default_allow_network=false", "--lockfile_mode=off", "--jobs=2"]


def checksum(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inputs(source):
    if source.is_symlink():
        raise ValueError("use regular input files")
    if source.is_file() and source.suffix == ".rt":
        yield Path("src/main.rt"), source
        return
    if not (source / "src/main.rt").is_file():
        raise ValueError("expected a .rt file or a project with src/main.rt")
    for folder in ("src", "specs", "proofs", "lemmas"):
        directory = source / folder
        if directory.is_symlink():
            raise ValueError("linked input directory")
        if not directory.exists():
            continue
        if not directory.is_dir():
            raise ValueError("invalid input directory")
        for path in sorted(directory.rglob("*")):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError("only regular source inputs are supported")
            if path.is_file():
                if path.name in ("BUILD", "BUILD.bazel", "MODULE.bazel"):
                    raise ValueError("nested Bazel packages are unsupported")
                yield path.relative_to(source), path


def key(source):
    files = [(str(name), checksum(path)) for name, path in inputs(source)]
    contents = json.dumps(["rattle-verdict-v1", BUILD, MODULE, FLAGS, files], separators=(",", ":"))
    return hashlib.sha256(contents.encode()).hexdigest()


def update(job, state, **details):
    result = {"job": job.name, "state": state, "time_ns": time.time_ns(), **details}
    with tempfile.NamedTemporaryFile("w", dir=job, delete=False) as file:
        json.dump(result, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, job / "status.json")
    return result


def queue(source, store):
    if source.is_dir() and (source.resolve() == store.resolve() or source.resolve() in store.resolve().parents):
        raise ValueError("store jobs outside the source tree")
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    job = store / key(source)
    if not job.exists():
        with tempfile.TemporaryDirectory(dir=store) as tmp:
            snapshot = Path(tmp) / "job"
            project = snapshot / "input"
            for name, path in inputs(source):
                target = project / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            if key(project) != job.name or key(source) != job.name:
                raise ValueError("source changed while snapshotting")
            try:
                snapshot.rename(job)
            except OSError:
                if not job.is_dir():
                    raise
    if key(job / "input") != job.name:
        raise ValueError("stored inputs are stale or damaged")
    return job


def status(source, store):
    job = store / key(source)
    path = job / "status.json"
    if not path.exists():
        return {"job": job.name, "state": "pending", "reason": "no result for these exact inputs"}
    record = json.loads(path.read_text())
    if record.get("job") != job.name or key(job / "input") != job.name:
        raise ValueError("result does not match the stored inputs")
    if record["state"] == "running":
        with lock(job) as held:
            if held:
                # A dead worker released its lock before committing a result.
                record = json.loads(path.read_text())
                if record["state"] == "running":
                    return {"job": job.name, "state": "pending", "reason": "worker interrupted, retry"}
    return record


@contextmanager
def lock(job):
    with (job / "worker.lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def verdict_action(graph):
    selected = [a for a in graph.get("actions", []) if a.get("mnemonic") == "RattleVerdict"]
    if len(selected) != 1:
        return False
    action, = selected
    words = action.get("arguments", [])
    forbidden = ("--trial", "--only", "--unproved", "--unproved-module", "--axiom", "--no-callees")
    return ("verdict" in words and not any(w.partition("=")[0] in forbidden for w in words)
            and any(t.get("id") == action.get("targetId") and t.get("label", "").lstrip("@") == "//:program"
                    for t in graph.get("targets", [])))


def execute(command, cwd, out, err, deadline):
    with out.open("wb") as stdout, err.open("ab") as stderr, subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
            start_new_session=True) as proc:
        try:
            return proc.wait(timeout=max(0, deadline - time.monotonic()))
        except BaseException:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            raise


def worker(job, tree, bazel, timeout):
    with lock(job) as held:
        if not held:
            return {"job": job.name, "state": "running"}
        if key(job / "input") != job.name:
            return update(job, "refused", reason="damaged snapshot")
        status_file = job / "status.json"
        if status_file.exists():
            saved = json.loads(status_file.read_text())
            if saved.get("job") == job.name and saved.get("state") == "verdict-build-completed":
                return saved
        compiler = tree / "build/rattle"
        if platform.system() != "Linux":
            return update(job, "pending", reason="the full Rattle proof compiler requires Linux")
        if not (compiler.is_file() and os.access(compiler, os.X_OK) and
                (tree / "bazel/proofs.bzl").is_file() and (tree / "MODULE.bazel").is_file()):
            return update(job, "pending", reason="full checkout and build/rattle required")
        if not bazel or not Path(bazel).is_file() or not os.access(bazel, os.X_OK):
            return update(job, "pending", reason="installed Bazel executable required")
        evidence = {"compiler_sha256": checksum(compiler), "bazel_sha256": checksum(bazel),
                    "rules_sha256": checksum(tree / "bazel/proofs.bzl")}
        update(job, "running", **evidence)
        end = time.monotonic() + timeout
        try:
            with tempfile.TemporaryDirectory(dir=job) as tmp:
                workspace = Path(tmp) / "workspace"
                shutil.copytree(job / "input", workspace)
                (workspace / "MODULE.bazel").write_text(MODULE.format(path=json.dumps(str(tree))))
                (workspace / "BUILD.bazel").write_text(BUILD)
                if key(workspace) != job.name:
                    raise ValueError("input mismatch")
                command = [str(bazel), "--batch", "--ignore_all_rc_files"]
                graph, log = job / "actions.json", job / "build.log"
                log.write_text("")
                query = command + ["aquery", *FLAGS, "--output=jsonproto", "--include_commandline",
                                   'mnemonic("RattleVerdict", //:program)']
                if execute(query, workspace, graph, log, end):
                    return update(job, "pending", reason="Bazel analysis unavailable, see build.log", **evidence)
                if not verdict_action(json.loads(graph.read_text())):
                    return update(job, "refused", reason="no eligible RattleVerdict action", **evidence)
                evidence["action_graph_sha256"] = checksum(graph)
                code = execute(command + ["build", *FLAGS, "//:program"], workspace,
                               job / "build.stdout", log, end)
                if code:
                    return update(job, "build-failed", exit_status=code, **evidence)
                if (key(workspace) != job.name or key(job / "input") != job.name
                        or checksum(compiler) != evidence["compiler_sha256"]
                        or checksum(tree / "bazel/proofs.bzl") != evidence["rules_sha256"]
                        or checksum(bazel) != evidence["bazel_sha256"]):
                    raise ValueError("inputs changed during proof build")
                return update(job, "verdict-build-completed", **evidence)
        except subprocess.TimeoutExpired:
            return update(job, "timed-out", **evidence)
        except (OSError, ValueError, TypeError) as err:
            return update(job, "refused", reason=str(err), **evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "status", "worker"])
    parser.add_argument("source", help=".rt, project directory, or for worker a queued job ID")
    parser.add_argument("--store", required=True, type=Path, help="trusted private job directory")
    parser.add_argument("--tree", type=Path, default=Path(__file__).resolve().parents[2] / "rattle",
                        help="full Linux rattle/ checkout with build/rattle")
    parser.add_argument("--bazel", type=Path, help="installed Bazel binary with cached dependencies")
    parser.add_argument("--timeout", type=int, default=3600)
    args = parser.parse_args()
    store = args.store.resolve()
    if not 0 < args.timeout <= 86400:
        parser.error("timeout must be in (0, 86400]")
    if args.command == "status":
        return status(Path(args.source), store)
    # A Bazelisk wrapper can download Bazel before the --nofetch flag takes
    # effect. Only invoke an explicitly selected local Bazel binary.
    bazel = args.bazel.resolve() if args.bazel else None
    if args.command == "worker":
        if not re.fullmatch("[0-9a-f]{64}", args.source):
            parser.error("worker requires a job ID")
        return worker(store / args.source, args.tree.resolve(), bazel, args.timeout)
    job = queue(Path(args.source), store)
    cmd = [sys.executable, "-B", str(Path(__file__).resolve()), "worker", job.name,
           "--store", str(store), "--tree", str(args.tree.resolve()), "--timeout", str(args.timeout)]
    if bazel:
        cmd.extend(["--bazel", str(bazel)])
    # Keep one worker per content key. Launching another identical job must
    # never convert a completed proof build to an unavailable-tool status.
    with lock(job) as held:
        if not held:
            return {"job": job.name, "state": "running"}
        record = job / "status.json"
        if record.exists() and json.loads(record.read_text()).get("state") == "verdict-build-completed":
            return json.loads(record.read_text())
        result = update(job, "pending", reason="queued")
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (OSError, ValueError, KeyError) as failure:
        sys.exit(f"proof: {failure}")
