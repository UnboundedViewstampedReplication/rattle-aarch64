#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare a candidate and the live version in separate deny-by-default Mac sandboxes.

Both programs receive only explicitly shared scalar values from a read-only
snapshot. This command never stages or activates code. Program output stays
private. Use --probe to check that this host permits sandbox-exec.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
import argparse
import json
import os
from pathlib import Path
import platform
import selectors
import signal
import sqlite3
import struct
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent
SANDBOX = Path("/usr/bin/sandbox-exec")
PROFILE = ROOT / "restrict.sb"
LIMIT = 1024 * 1024


class Unavailable(RuntimeError):
    """The host cannot apply the required sandbox."""


def invocation(program, words):
    return [str(SANDBOX), "-D", f"APP={program}", "-f", str(PROFILE), str(program), *words]


def probe():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise Unavailable("requires Apple Silicon macOS")
    if not os.access(SANDBOX, os.X_OK) or not PROFILE.is_file():
        raise Unavailable("missing sandbox-exec or required profile")
    try:
        result = subprocess.run(invocation("/usr/bin/true", []), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                cwd="/", env={}, close_fds=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unavailable("sandbox probe could not start") from exc
    if result.returncode:
        # Only the constant /usr/bin/true probe can expose its startup diagnostic.
        detail = result.stderr[:1024].decode("utf-8", "replace").strip()
        status = str(result.returncode)
        if result.returncode < 0:
            with suppress(ValueError):
                status += f" ({signal.Signals(-result.returncode).name})"
        raise Unavailable(f"sandbox probe failed with status {status}: {detail or 'no diagnostic'}")


def public_input(encoded, keys, scalar):
    state = json.loads(encoded)
    if isinstance(state, dict):
        if scalar or any(k not in state for k in keys):
            raise ValueError("invalid scalar selection")
        chosen = {k: state[k] for k in keys}
        if any(isinstance(v, (list, dict)) for v in chosen.values()):
            raise ValueError("nested sharing is unsupported")
    elif scalar and not keys and not isinstance(state, list):
        chosen = state
    elif keys or scalar:
        raise ValueError("invalid scalar selection")
    else:
        chosen = None
    data = (json.dumps(chosen, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if len(data) > LIMIT:
        raise ValueError("shared input exceeds 1 MiB")
    return data


def snapshot(path, session, keys, scalar):
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        row = db.execute("SELECT id,program,state FROM versions WHERE session=? "
                         "ORDER BY id DESC LIMIT 1", (session,)).fetchone()
        if row is None:
            raise ValueError("no active version")
    return row[0], row[1], public_input(row[2], keys, scalar)


def pump(proc, data, timeout):
    """Use pipes only. Never pass a temporary file or live database descriptor."""
    end = time.monotonic() + timeout
    out = bytearray()
    sent = 0
    with selectors.DefaultSelector() as streams:
        streams.register(proc.stdin, selectors.EVENT_WRITE)
        streams.register(proc.stdout, selectors.EVENT_READ)
        while streams.get_map():
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("trial timed out")
            for key, _ in streams.select(remaining):
                if key.fileobj is proc.stdin:
                    try:
                        sent += os.write(key.fd, data[sent:sent+512])
                    except BrokenPipeError:
                        sent = len(data)
                    if sent == len(data):
                        streams.unregister(key.fd)
                        proc.stdin.close()
                else:
                    block = os.read(key.fd, 16384)
                    if not block:
                        streams.unregister(key.fd)
                    elif len(out) + len(block) > LIMIT:
                        raise ValueError("trial output too large")
                    else:
                        out.extend(block)
    if proc.wait(timeout=max(0, end - time.monotonic())):
        raise ValueError("sandboxed action failed")
    return json.dumps(json.loads(out.decode("utf-8")), sort_keys=True, allow_nan=False)


def isolated(code, data, words, timeout):
    if (len(code) < 32 or len(code) > 256 * LIMIT or
            struct.unpack_from("<4I", code) != (0xfeedfacf, 0x100000c, 0, 2)):
        raise ValueError("expected a thin arm64 executable")
    with tempfile.TemporaryDirectory(prefix="rattle-trial-") as work:
        program = Path(work).resolve() / "app"
        program.write_bytes(code)
        program.chmod(0o500)
        # Restriction and execution are one operation. There is no direct run path.
        with subprocess.Popen(invocation(program, words), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env={}, cwd=work, close_fds=True,
                              start_new_session=True, bufsize=0) as proc:
            try:
                return pump(proc, data, timeout)
            except BaseException:
                if proc.poll() is None:
                    # macOS says EPERM for a group whose processes have ended.
                    with suppress(ProcessLookupError, PermissionError):
                        os.killpg(proc.pid, signal.SIGKILL)
                raise


def compare(database, session, candidate, words, keys=(), scalar=False, timeout=5):
    probe()
    if not words or not 0 < timeout <= 600:
        raise ValueError("invalid trial action or time limit")
    version, current, data = snapshot(database, session, keys, scalar)
    if not candidate.is_file() or candidate.stat().st_size > 256 * LIMIT:
        raise ValueError("expected a local executable")
    proposal = candidate.read_bytes()
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(isolated, current, data, words, timeout)
        b = pool.submit(isolated, proposal, data, words, timeout)
        equal = a.result() == b.result()
    return {"event": "sandboxed-trial", "version": version, "match": equal}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="test enforcement availability only")
    parser.add_argument("--db", type=Path, default=Path(".rattle-live.sqlite"))
    parser.add_argument("--session", default="main")
    parser.add_argument("--timeout", type=float, default=5)
    fields = parser.add_mutually_exclusive_group()
    fields.add_argument("--share", action="append", default=[], metavar="KEY",
                        help="copy only this top-level scalar, repeat for more")
    fields.add_argument("--share-scalar", action="store_true", help="share a scalar root value")
    parser.add_argument("candidate", nargs="?", type=Path)
    parser.add_argument("words", nargs=argparse.REMAINDER, help="action and arguments")
    args = parser.parse_args()
    if not args.probe and not (args.candidate and args.words):
        parser.error("provide a native candidate and action, or --probe")
    try:
        if args.probe:
            probe()
            result = {"event": "probe", "available": True}
        else:
            result = compare(args.db, args.session, args.candidate, args.words, args.share,
                             args.share_scalar, args.timeout)
        print(json.dumps(result))
        return 0
    except Unavailable as exc:
        print(json.dumps({"event": "unavailable", "reason": str(exc)}))
        return 2
    except (OSError, ValueError, RecursionError, sqlite3.Error, subprocess.SubprocessError):
        print(json.dumps({"event": "refused"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
