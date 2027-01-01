#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Update a local stateful program. Each action runs a fresh trusted executable.

The executable receives an action in argv[1], further words as arguments and
one JSON state on stdin. Exit zero and print the next state as JSON on stdout.
A candidate must handle "migrate", starting with null for a new project.
Keep programs deterministic and free of side effects. This is not a sandbox.
SQLite commits the executable and state together. Undo keeps the latest state
by asking the older program to migrate it. Eight versions are retained.

  python3 macos/live.py new game
  cd game
  python3 ../macos/live.py watch --image MY_IMAGE main.rt
  # In another terminal inside game
  python3 ../macos/live.py send win
  python3 ../macos/live.py status
  python3 ../macos/live.py undo

Use build for one cross.py build or load for an existing native executable.
With a local bootstrap installed, replace --image MY_IMAGE by --native PREFIX.
This development tool runs unproved programs. Use status --show-state for private state.
Use --editor NAME to stage a proposal instead of activating a build.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import sqlite3
import sys
import tempfile
import time

if __package__:
    from .compare import run
    from .trials import trial as sandbox
else:
    from compare import run
    from trials import trial as sandbox

HERE = Path(__file__).resolve().parent
ERRORS = (OSError, ValueError, RuntimeError, sqlite3.Error)
KEEP = 8


def encode(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False, sort_keys=True)


def event(name, **details):
    print(encode({"event": name, **details}), flush=True)


def started(command, data, timeout, executable):
    """Run a file that was just written. Linux refuses that while any process has it open for
    writing, as another thread's child does between its fork and its exec."""
    end = time.monotonic() + timeout
    while True:
        try:
            return run("action", command, data, timeout, executable)
        except OSError as error:
            if error.errno != errno.ETXTBSY or time.monotonic() > end:
                raise
            time.sleep(0.001)


def transition(code, state, words, timeout, confine=False):
    if confine:
        sandbox.probe()  # Raises rather than run without the policy.
    with tempfile.TemporaryDirectory(prefix="rattle-action-") as work:
        # The policy names the real path, and /var is a link to /private/var.
        executable = Path(work).resolve() / "app"
        executable.write_bytes(code)
        executable.chmod(0o700)
        data = (state + "\n").encode()
        if confine:
            result = run("action", sandbox.invocation(str(executable), list(words)), data,
                         timeout, cwd="/", env={})
        else:
            result = started(["app", *words], data, timeout, str(executable))
    if result.status:
        raise ValueError(f"action failed with status {result.status}")
    try:
        # Re-encode to reject NaN/Infinity and give every run a single line.
        next_state = encode(json.loads(result.stdout.decode("utf-8")))
    except (ValueError, RecursionError) as exc:
        raise ValueError("action returned invalid JSON") from exc
    if len(next_state) > 1024 * 1024:
        raise ValueError("state exceeds 1 MiB")
    return next_state


def confined(database):
    """Whether this database's programs may only run in the sandbox."""
    with closing(sqlite3.connect(str(database), timeout=30)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS policy (name TEXT PRIMARY KEY)")
        return db.execute("SELECT 1 FROM policy WHERE name='confine'").fetchone() is not None


@contextmanager
def closing_transaction(database):
    with closing(sqlite3.connect(str(database), timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def identifier(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", name):
        raise ValueError("use a short alphanumeric session or editor name")
    return name


def setup(db):
    db.execute("PRAGMA synchronous=FULL")
    db.execute("BEGIN IMMEDIATE")
    db.execute("""CREATE TABLE IF NOT EXISTS versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL,
        program BLOB NOT NULL, state TEXT NOT NULL, digest TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS proposals (
        session TEXT, editor TEXT, ticket TEXT UNIQUE, base INTEGER, old TEXT,
        program BLOB, state TEXT, digest TEXT, PRIMARY KEY(session,editor))""")
    db.execute("""CREATE TABLE IF NOT EXISTS history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, stamp INTEGER, record TEXT)""")
    db.execute("CREATE TABLE IF NOT EXISTS policy (name TEXT PRIMARY KEY)")


def activate(db, session, code, state, digest):
    version = db.execute("INSERT INTO versions(session,program,state,digest) VALUES (?,?,?,?)",
                         (session, code, state, digest)).lastrowid
    db.execute("DELETE FROM versions WHERE session=? AND id NOT IN "
               "(SELECT id FROM versions WHERE session=? ORDER BY id DESC LIMIT ?)",
               (session, session, KEEP))
    return version


def operate(args, code=None, digest=None):
    """One transaction. Only the local interface can authorize a replacement."""
    session, editor = identifier(args.session), args.editor
    if editor is not None:
        identifier(editor)
        if args.mode not in ("status", "trace", "load", "build", "watch", "trial", "pending"):
            raise ValueError("editors may stage and compare only")
        if getattr(args, "show_state", False):
            raise ValueError("editors cannot request private state")
    if code is None and not args.db.is_file():
        raise ValueError("no program yet, use build or load")
    if not args.db.exists():
        args.db.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(str(args.db), timeout=30)) as db, db:
        setup(db)
        # Once asked for, confinement stays with the database: every later
        # action, migration, undo and trial of every session runs confined.
        if getattr(args, "confine", False):
            db.execute("INSERT OR IGNORE INTO policy VALUES ('confine')")
        confine = db.execute("SELECT 1 FROM policy WHERE name='confine'").fetchone() is not None
        rows = db.execute("SELECT id,state,digest FROM versions WHERE session=? "
                          "ORDER BY id DESC LIMIT 2", (session,)).fetchall()
        current, state, source = rows[0] if rows else (None, "null", None)
        result = {"session": session, "version": current, "source": source}

        def record(kind, **fields):
            item = dict(result, event=kind, **fields)
            stamp = time.time_ns()
            cursor = db.execute("INSERT INTO history(session,stamp,record) VALUES (?,?,?)",
                                (session, stamp, encode(item)))
            within = getattr(args, "within", None)
            if within:
                within(db)  # What a caller keeps about this event is stored with it or not at all.
            return dict(item, sequence=cursor.lastrowid, timestamp_ns=stamp)

        def journal(version, action, after):
            """Let an embedding host record what ran, inside the same transaction."""
            hook = getattr(args, "journal", None)
            if hook:
                hook(db, version, action, state, after)

        def program(version):
            return db.execute("SELECT program FROM versions WHERE session=? AND id=?",
                              (session, version)).fetchone()[0]

        if args.mode == "trace":
            events = db.execute("SELECT id,stamp,record FROM history WHERE session=? "
                                "AND id>? ORDER BY id", (session, args.after))
            log = []
            for num, stamp, item in events:
                data = json.loads(item)
                if editor and data.get("editor", editor) != editor:
                    continue
                log.append(dict(data, sequence=num, timestamp_ns=stamp))
                if len(log) == 100:
                    break
            return dict(result, event="trace", events=log)
        if args.mode == "pending":
            drafts = db.execute("SELECT ticket,editor,base,digest FROM proposals "
                                "WHERE session=? AND (? IS NULL OR editor=?) ORDER BY editor",
                                (session, editor, editor))
            return dict(result, event="pending", proposals=[
                dict(ticket=t, editor=e, base=b, source=d) for t, e, b, d in drafts])
        if args.mode == "status":
            if not rows:
                raise ValueError("no active version in this session")
            if args.show_state:
                return dict(result, state=json.loads(state))
            return dict(result, event="status")
        if code is not None:
            migrated = transition(code, state, ["migrate"], args.timeout, confine)
            if editor:
                ticket = secrets.token_hex(12)
                db.execute("INSERT OR REPLACE INTO proposals VALUES (?,?,?,?,?,?,?,?)",
                           (session, editor, ticket, current, state, code, migrated, digest))
                return record("staged", ticket=ticket, editor=editor, candidate=digest)
            version = activate(db, session, code, migrated, digest)
            if current:
                journal(version, "migrate", migrated)
            return record("activated", previous=current, version=version, source=digest)
        if args.mode in ("trial", "approve", "reject"):
            row = db.execute("SELECT editor,base,old,program,state,digest FROM proposals "
                             "WHERE session=? AND ticket=?", (session, args.ticket)).fetchone()
            if row is None or (editor and row[0] != editor):
                raise ValueError("no such proposal in this session")
            owner, base, old, candidate, migrated, digest = row
            detail = dict(ticket=args.ticket, editor=owner, candidate=digest)
            if args.mode == "reject":
                db.execute("DELETE FROM proposals WHERE ticket=?", (args.ticket,))
                return record("declined", **detail)
            if (current, state) != (base, old):
                raise ValueError("the active version or state changed, stage again")
            if args.mode == "approve":
                version = activate(db, session, candidate, migrated, digest)
                journal(version, "migrate", migrated)
                db.execute("DELETE FROM proposals WHERE ticket=?", (args.ticket,))
                return record("approved", previous=current, version=version, source=digest, **detail)
            if not current:
                raise ValueError("no active version for comparison")
            words = [args.action, *args.words]
            other = migrated if args.migrated else state
            active = program(current)
            # Compare immutable snapshots without blocking another action.
            # Approval will recheck both the version and the saved state.
            db.commit()
            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(transition, active, state, words, args.timeout, confine)
                b = pool.submit(transition, candidate, other, words, args.timeout, confine)
                # Compare normalized JSON, including distinctions such as true vs 1.
                match = a.result() == b.result()
            return record("trial", match=match, identical_input=state == other, **detail)
        if not current:
            raise ValueError("no active version in this session")
        if args.mode == "fork":
            target = identifier(args.target)
            if db.execute("SELECT 1 FROM versions WHERE session=?", (target,)).fetchone():
                raise ValueError("session already exists")
            version = activate(db, target, program(current), state, source)
            return record("forked", target=target, target_version=version)
        if args.mode == "undo":
            if len(rows) < 2:
                raise ValueError("no older version available")
            db.execute("DELETE FROM versions WHERE id=?", (current,))
            previous, _, digest = rows[1]
            # An unsuccessful reverse migration also rolls back the deletion.
            migrated = transition(program(previous), state, ["migrate"], args.timeout, confine)
            db.execute("UPDATE versions SET state=? WHERE id=?", (migrated, previous))
            journal(previous, "migrate", migrated)
            return record("undone", previous=current, version=previous, source=digest)
        if args.mode != "send" or args.action == "migrate":
            raise ValueError("expected an application action")
        after = transition(program(current), state, [args.action, *args.words], args.timeout, confine)
        db.execute("UPDATE versions SET state=? WHERE id=?", (after, current))
        journal(current, args.action, after)
        return record("applied")


def editor_request(database, session, editor, operation, *, executable=None,
                   ticket=None, action=None, words=(), migrated=False, after=0, timeout=5):
    """Restricted adapter for a local editor. The caller supplies a trusted binary."""
    if operation not in ("stage", "trial", "trace", "pending", "status"):
        raise ValueError("approval is available only through the local owner CLI")
    args = argparse.Namespace(db=Path(database), session=session, editor=identifier(editor),
                              mode="load" if operation == "stage" else operation,
                              ticket=ticket, action=action, words=words, migrated=migrated,
                              after=after, timeout=seconds(timeout), show_state=False)
    if operation == "stage":
        if not executable:
            raise ValueError("stage requires an executable")
        return install(args, Path(executable))
    if operation == "trial" and (not ticket or not action):
        raise ValueError("trial requires a ticket and an action")
    return operate(args)


# The one macro that reads another file, with the literal forms of its argument.
INCLUDE = re.compile(rb'include_str\s*!\s*[(\[{]\s*(?:"((?:[^"\\]|\\.)*)"|r(#*)"(.*?)"\2)', re.S)


def included(files, top):
    """The files that these sources name in include_str!, whether they exist or not."""
    found = set()
    for source in files:
        if source.suffix not in (".rt", ".rs"):
            continue
        for plain, _, raw in INCLUDE.findall(source.read_bytes()):
            name = plain.replace(rb'\"', b'"').replace(rb"\\", b"\\") if plain else raw
            path = Path(os.path.normpath(source.parent / os.fsdecode(name)))
            if top in path.parents:
                found.add(path)
    return found


def fingerprint(source, llvm=False):
    digest = hashlib.sha256()
    files = [source]
    if llvm:
        files.append(source.with_suffix(".state.json"))
    elif source.suffix in (".rt", ".crates"):
        files.extend(sorted(p for p in source.parent.rglob("*")
                            if p.suffix in (".rt", ".rs", ".crates") and p != source and p.is_file()))
        files.extend(sorted(included(files, source.parent) - set(files)))
    for path in files:
        digest.update(os.fsencode(path.relative_to(source.parent)) + b"\0")
        # An included file that is missing changes the digest when it appears.
        absent = path != source and not path.is_file()
        digest.update(b"" if absent else hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def build(args, digest, commit=None):
    source = args.source
    event("building", path=str(source), source=digest)
    with tempfile.TemporaryDirectory(prefix="rattle-build-") as tmp:
        binary = Path(tmp) / "app"
        cmd = [sys.executable, "-B"]
        if args.llvm:
            cmd.append(str(HERE / "live/step.py"))
        elif args.native:
            cmd.extend([str(HERE / "bootstrap/build.py"), args.native])
        else:
            cmd.append(str(HERE / "cross.py"))
        cmd.extend([str(source), "-o", str(binary)])
        for key in ("image", "compiler", "library", "cache"):
            option = getattr(args, key)
            if option:
                cmd.extend(["--" + key, option])
        result = run("build", cmd, b"", args.build_timeout)
        if result.status:
            detail = result.stderr[-2048:].decode("utf-8", "replace")
            raise ValueError(f"build failed with status {result.status} {detail}".rstrip())
        if digest != fingerprint(source, args.llvm):
            raise ValueError("source changed during build")
        return (commit or install)(args, binary, digest)


def install(args, binary, digest=None):
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("expected an executable file")
    if binary.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("executable exceeds 256 MiB")
    code = binary.read_bytes()
    return operate(args, code, digest or hashlib.sha256(code).hexdigest())


def watch(args):
    # Wait for the same contents twice. A failed edit is tried once, and
    # editing another module schedules another build without restarting.
    seen, attempted = None, None
    while True:
        try:
            digest = fingerprint(args.source, args.llvm)
            if digest == seen and digest != attempted:
                attempted = digest
                print(encode(build(args, digest)), flush=True)
            seen = digest
        except ERRORS as error:
            message = str(error)
            if message != seen:
                event("rejected", error=message)
            seen = message
        time.sleep(args.interval)


def seconds(value):
    value = float(value)
    if not 0 < value <= 86400:
        raise argparse.ArgumentTypeError("expected seconds in (0, 86400]")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=Path(".rattle-live.sqlite"),
                        help="trusted local SQLite file (default .rattle-live.sqlite)")
    parser.add_argument("--timeout", type=seconds, default=5, help="seconds per action (default 5)")
    parser.add_argument("--confine", action="store_true",
                        help="run this database's programs in the sandbox of trials/restrict.sb from now on")
    parser.add_argument("--session", default="main", type=identifier, help="independent state and version history")
    parser.add_argument("--editor", type=identifier, help="stage builds and restrict operations to this editor")
    sub = parser.add_subparsers(dest="mode", required=True)
    new = sub.add_parser("new", help="create a score keeper in a new directory")
    new.add_argument("directory", type=Path)
    template = new.add_mutually_exclusive_group()
    template.add_argument("--llvm", action="store_true", help="use the pure u32 step template")
    template.add_argument("--web", action="store_true", help="create a live page with source marks")
    sub.add_parser("load", help="activate a trusted native executable").add_argument("binary", type=Path)
    for mode in ("build", "watch"):
        cmd = sub.add_parser(mode, help="build once" if mode == "build" else "rebuild on source changes")
        cmd.add_argument("source", type=Path, help=".rt or .crates with --image or --native, or prepared .s")
        target = cmd.add_mutually_exclusive_group()
        target.add_argument("--llvm", action="store_true", help="compile a pure .rt step via LLVM O3")
        target.add_argument("--image", help="local Linux ARM64 image")
        target.add_argument("--native", metavar="PREFIX", help="native bootstrap installation")
        cmd.add_argument("--cache", help="native compilation cache outside the project")
        cmd.add_argument("--compiler", help="compiler path inside the image")
        cmd.add_argument("--library", help="Rattle library source directory")
        cmd.add_argument("--build-timeout", type=seconds, default=600, help="build limit in seconds")
        if mode == "watch":
            cmd.add_argument("--interval", type=seconds, default=0.5, help="poll interval in seconds")
    send = sub.add_parser("send", help="apply one action")
    send.add_argument("action")
    send.add_argument("words", nargs=argparse.REMAINDER)
    status = sub.add_parser("status", help="read the current version")
    status.add_argument("--show-state", action="store_true", help="include private state in this response only")
    sub.add_parser("fork", help="copy active state to an independent session").add_argument("target", type=identifier)
    sub.add_parser("pending", help="list staged proposals and approval tickets")
    for mode in ("approve", "reject"):
        sub.add_parser(mode, help=f"{mode} an exact staged proposal").add_argument("ticket")
    trial = sub.add_parser("trial", help="compare two programs without changing state")
    trial.add_argument("--migrated", action="store_true", help="test the candidate on migrated state")
    trial.add_argument("ticket")
    trial.add_argument("action")
    trial.add_argument("words", nargs=argparse.REMAINDER)
    trace = sub.add_parser("trace", help="up to 100 committed events in this session")
    trace.add_argument("--after", type=int, default=0, help="return events after this sequence number")
    sub.add_parser("undo", help="reactivate the previous program with the current state")
    args = parser.parse_args()
    if args.mode in ("build", "watch"):
        if args.llvm and (args.library or args.compiler or args.source.suffix != ".rt"):
            parser.error("--llvm requires a .rt step and its .state.json file")
        if args.native and (args.library or args.compiler):
            parser.error("--native includes a matching library and compiler")
        if args.cache and not args.native:
            parser.error("--cache requires --native")
    try:
        if args.mode == "new":
            args.directory.mkdir(mode=0o700)
            if args.web:
                for path in ("app.crates", "main.rt", "widgets/lib.rt", "page/lib.rt"):
                    output = args.directory / path
                    output.parent.mkdir(exist_ok=True)
                    shutil.copyfile(HERE / "page/demo" / path, output)
            else:
                source = "step.rt" if args.llvm else "main.rt"
                shutil.copyfile(HERE / "live" / source, args.directory / "main.rt")
                if args.llvm:
                    (args.directory / "main.state.json").write_text(encode({"schema": "u32"}) + "\n")
            (args.directory / ".gitignore").write_text(".rattle-live.sqlite*\n")
            event("created", path=str(args.directory / ("app.crates" if args.web else "main.rt")))
        elif args.mode == "load":
            print(encode(install(args, args.binary)), flush=True)
        elif args.mode == "build":
            print(encode(build(args, fingerprint(args.source, args.llvm))), flush=True)
        elif args.mode == "watch":
            # A background shell may have passed us an ignored SIGINT.
            signal.signal(signal.SIGINT, signal.default_int_handler)
            watch(args)
        else:
            print(encode(operate(args)), flush=True)
    except ERRORS as error:
        event("rejected", error=str(error))
        return 1
    except KeyboardInterrupt:
        event("stopped")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
