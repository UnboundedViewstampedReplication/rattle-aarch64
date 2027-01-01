#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Poll a single Boolean contract or read the status of the exact current inputs."""
import argparse
import fcntl
import json
import math
import os
from pathlib import Path
import sys
import time

import check

KIND = "rattle-macos-boolean-v1"


def inputs(source, checker):
    _, hashes = check.snapshot(source, checker)
    return dict(**hashes, source=str(source.resolve()), checker=str(checker.resolve()))


def read(directory):
    path = directory / "status.json"
    if not path.exists() and not path.is_symlink():
        return {}
    state = check.load(path)
    if state.get("kind") != KIND:
        raise ValueError(f"unrelated state file: {path}")
    return state


def status(source, checker, directory):
    try:
        # Even a stopped or slow watcher must never vouch for a previous edit.
        if not directory.is_dir():
            raise ValueError("no watch directory")
        check.private(directory)
        state = read(directory)
        identity = inputs(source, checker)
        if state.get("inputs") != identity:
            raise ValueError("no status for the current inputs")
        if state.get("status") == "checked":
            result = state.get("report", {})
            if not isinstance(result, dict) or any(
                    result.get(key) != value for key, value in identity.items()
                    if key.endswith("_sha256")):
                raise ValueError("report content does not match the inputs")
        return state
    except check.ERRORS as error:
        return dict(status="stale", error=str(error))


def publish(directory, identity, status, **details):
    state = dict(kind=KIND, inputs=identity, status=status, **details)
    check.store(directory / "status.json", state)
    print(json.dumps(state, sort_keys=True, ensure_ascii=False), flush=True)
    return state


def watch(source, checker, directory, cache=None, interval=1.0, once=False):
    check.private(directory)
    with os.fdopen(os.open(directory / "writer.lock",
                          os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "wb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        read(directory)  # Refuse to replace an unrelated file.
        previous = None
        while True:
            try:
                identity = inputs(source, checker)
            except check.ERRORS as error:
                message = str(error)
                if message != previous:
                    state = publish(directory, None, "error", error=message)
                previous = message
            else:
                if identity != previous:
                    publish(directory, identity, "checking")
                    try:
                        report = check.check(source, checker, cache)
                        state = dict(status="checked", report=report)
                    except check.Rejected as error:
                        state = dict(status="rejected", error=str(error))
                    except check.ERRORS as error:
                        state = dict(status="error", error=str(error))
                    try:
                        current = inputs(source, checker)
                    except check.ERRORS:
                        current = None
                    if current != identity:
                        state = dict(status="stale", error="inputs changed while checking")
                    state = publish(directory, identity, **state)
                    previous = identity
            if once:
                return state
            time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "status"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--checker", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True, help="trusted private directory")
    parser.add_argument("--cache", type=Path, help="optional trusted private receipt directory")
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--once", action="store_true", help="check once, then stop")
    args = parser.parse_args()
    if not math.isfinite(args.interval) or not 0.1 <= args.interval <= 3600:
        parser.error("--interval must be 0.1 to 3600 seconds")
    try:
        if args.command == "status":
            state = status(args.source, args.checker, args.state)
            print(json.dumps(state, sort_keys=True, ensure_ascii=False))
        else:
            state = watch(args.source, args.checker, args.state, args.cache,
                          args.interval, args.once)
        return {"checked": 0, "rejected": 1}.get(state.get("status"), 2)
    except KeyboardInterrupt:
        return 130
    except check.ERRORS as error:
        parser.exit(2, f"watch: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
