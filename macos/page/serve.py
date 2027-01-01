#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Serve a running Rattle program as a page on 127.0.0.1 and swap in saved edits.

  python3 macos/page/serve.py --native PREFIX path/to/main.rt

The program follows macos/live.py's protocol (action in argv, JSON state on
stdin, next state on stdout). Its "view" action prints the page as JSON:
{"elements":[{"kind":"text"|"button","text":..,"action":..}]}. An element may also
say where it was made, as demo/page/lib.rt does: "at" (file, line, column) and
"chain". The server keeps the source of every version it built and shows that.
The printed URL carries this run's owner token. Trusted programs only.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
from pathlib import Path
import secrets
from socketserver import TCPServer
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE), str(HERE.parent / "trace")]
sys.dont_write_bytecode = True
import live  # noqa: E402
from editors import Editors  # noqa: E402
from compose import Composer  # noqa: E402

LIMIT = 64 * 1024
IDLE = 30  # seconds after which a silent viewing session is over
HIDDEN = "[private]"
JOURNAL = 10000  # steps kept for replay


class App:
    """The live database of macos/live.py plus the watcher that fills it."""

    def __init__(self, source, database, native, timeout=5, tick=None, confine=False):
        self.source, self.database, self.timeout = Path(source).resolve(), Path(database), timeout
        self.tick, self.paused, self.lock = tick, False, threading.Lock()
        self.files = threading.Lock()  # Held while the owner's files change or are looked at.
        self.confine = confine
        self.database_rows("SELECT 1")
        self.editors = Editors(self)
        self.trial = Composer(self)
        self.viewers = {}  # session -> [fields disclosed to it, last heard from]
        self.native, self.problem, self.stop = str(native), None, threading.Event()
        try:
            self.editors.finish_keep()
        except live.ERRORS as error:
            self.problem = str(error)

    def arguments(self, mode, **extra):
        values = dict(db=self.database, session="main", editor=None, mode=mode,
                      timeout=self.timeout, show_state=False, source=self.source, llvm=False,
                      native=self.native, image=None, compiler=None, library=None, cache=None,
                      build_timeout=600, confine=self.confine, journal=self.journal)
        values.update(extra)
        return argparse.Namespace(**values)

    def watch(self):
        seen, attempted, compiler = None, None, self.compiler()
        while not self.stop.is_set():
            try:
                if attempted is None:
                    # A restart is no edit: what was built before stays as the owner left it.
                    attempted = dict(self.database_rows("SELECT compiler,digest FROM watched"))
                with self.files:
                    self.editors.finish_keep()
                    digest = live.fingerprint(self.source)
                    texts = self.sources()
                if digest == seen and digest != attempted.get(compiler):
                    attempted[compiler] = digest

                    def note(db, digest=digest, texts=texts):
                        self.record(db, digest, texts)
                        db.execute("DELETE FROM watched")
                        db.execute("INSERT INTO watched VALUES (?,?)", (compiler, digest))

                    live.build(self.arguments("build", within=note), digest, self.commit)
                    self.problem = None
                seen = digest
            except live.ERRORS as error:
                self.problem = str(error)
                if isinstance(error, live.sqlite3.Error):
                    attempted = None  # The storage failed, not the edit. Try that again.
            self.stop.wait(0.3)

    def compiler(self):
        """Another compiler is a reason to build the same sources again."""
        program = Path(self.native) / "bin/rattle-bootstrap"
        return f"{program} {program.stat().st_mtime_ns if program.is_file() else 0}"

    def commit(self, args, binary, digest):
        """Activate a build between two actions, never in the middle of one."""
        with self.lock:
            return live.install(args, binary, digest)

    def viewer(self, session):
        """The fields disclosed to a live session. Ends the sessions that fell silent."""
        now = time.monotonic()
        for name in [n for n, (_, seen) in list(self.viewers.items()) if now - seen > IDLE]:
            self.viewers.pop(name, None)
        if session not in self.viewers:
            return None
        self.viewers[session][1] = now
        return self.viewers[session][0]

    def shown(self, session):
        """A snapshot for the browser: no state, and private text only where asked for."""
        data = self.snapshot()
        del data["state"]
        fields = self.viewer(session) or set()
        for item in data["view"]["elements"]:
            if "private" in item and item["private"] not in fields:
                item["text"], item["hidden"] = HIDDEN, True
        return data

    def current_version(self):
        current = self.current()
        if current is None:
            raise ValueError("no version yet")
        return current[0]

    def current(self):
        """The active version and its state as stored, or None before the first build."""
        try:
            rows = self.database_rows("SELECT id,state,program FROM versions "
                                      "WHERE session='main' ORDER BY id DESC LIMIT 1")
        except live.sqlite3.OperationalError as error:
            if "no such table" not in str(error):
                raise
            return None
        return rows[0] if rows else None

    def journal(self, db, version, action, before, after):
        """What ran, on which state, giving which state. Enough to run it again."""
        db.execute("INSERT OR IGNORE INTO programs SELECT id,program FROM versions WHERE id=?", (version,))
        db.execute("INSERT INTO journal(version,action,before,after) VALUES (?,?,?,?)",
                   (version, action, before, after))
        db.execute("DELETE FROM journal WHERE id <= (SELECT max(id) FROM journal) - ?", (JOURNAL,))

    def replay(self, programs=None):
        """Run the journal again. Return the number of steps, or raise at the first difference."""
        rows = self.database_rows("SELECT id,version,action,before,after FROM journal ORDER BY id")
        state = rows[0][3] if rows else None
        for number, version, action, before, after in rows:
            code = self.database_rows("SELECT program FROM programs WHERE version=?",
                                      ((programs or {}).get(version, version),))[0][0]
            if before != state:
                raise ValueError(f"step {number} does not follow the one before it")
            state = live.transition(code, state, [action], self.timeout, live.confined(self.database))
            if state != after:
                raise ValueError(f"step {number} ({action}, version {version}) gave another state")
        return len(rows)

    def ticker(self):
        while not self.stop.wait(self.tick):
            try:
                if not self.paused and self.current() is not None:
                    self.action("tick", timed=True)
            except live.ERRORS as error:
                self.problem = str(error)

    def sources(self):
        """The text of every file that goes into a build, by its path in the project."""
        root = self.source.parent
        return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
                for p in sorted(root.rglob("*"))
                if p.suffix in (".rt", ".rs", ".crates", ".antt") and p.is_file()}

    def writing(self):
        """A transaction on the page's own tables."""
        return live.closing_transaction(self.database)

    def database_rows(self, query, values=()):
        self.database.touch(mode=0o600, exist_ok=True)
        with live.closing(live.sqlite3.connect(str(self.database), timeout=30)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS sources "
                       "(digest TEXT, path TEXT, text TEXT, PRIMARY KEY(digest,path))")
            db.execute("CREATE TABLE IF NOT EXISTS programs (version INTEGER PRIMARY KEY, program BLOB)")
            db.execute("CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                       "version INTEGER, action TEXT, before TEXT, after TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS writes (path TEXT PRIMARY KEY, before TEXT, "
                       "text TEXT, editor TEXT, theirs TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS watched (compiler TEXT, digest TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS bases "
                       "(editor TEXT, path TEXT, text TEXT, PRIMARY KEY(editor,path))")
            return db.execute(query, values).fetchall()

    def record(self, db, digest, texts):
        db.executemany("INSERT OR REPLACE INTO sources VALUES (?,?,?)",
                       [(digest, path, text) for path, text in texts.items()])

    def source_at(self, version, path, line):
        """The line of the source that the given version was built from."""
        rows = self.database_rows(
            "SELECT s.text FROM sources s JOIN versions v ON v.digest=s.digest "
            "WHERE v.id=? AND s.path=?", (version, path))
        if not rows:
            raise ValueError("no source recorded for that file and version")
        lines = rows[0][0].splitlines()
        if not isinstance(line, int) or not 1 <= line <= len(lines):
            raise ValueError("no such line in the recorded source")
        current = self.source.parent / path  # The path is one that was recorded.
        edited = not current.is_file() or current.read_text(encoding="utf-8") != rows[0][0]
        return {"file": path, "line": line, "text": lines[line - 1], "edited": edited}

    def snapshot(self):
        """The active version, its state and the view it draws of that state."""
        if self.current() is None:
            raise ValueError(self.problem or "no version yet")
        with self.lock:  # Waiting in SQLite instead can take seconds while others click.
            status = live.operate(self.arguments("status", show_state=True))
        code = self.program(status["version"])
        view = json.loads(live.transition(code, live.encode(status["state"]), ["view"], self.timeout,
                                          live.confined(self.database)))
        return {"version": status["version"], "source": status["source"],
                "state": status["state"], "view": view, "problem": self.problem,
                "timed": self.tick is not None, "paused": self.paused,
                "editors": sorted(self.editors.tokens), "proposals": self.editors.proposals(),
                "trial": self.trial.report()}

    def program(self, version):
        rows = self.database_rows("SELECT program FROM versions WHERE id=?", (version,))
        if not rows:
            raise ValueError("that version is gone, reload")
        return rows[0][0]

    def action(self, name, timed=False):
        if not isinstance(name, str) or not name.isidentifier() or name in ("view", "migrate"):
            raise ValueError("not an application action")
        with self.lock:
            if not (timed and self.paused):
                live.operate(self.arguments("send", action=name, words=[]))


class Local(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer also looks up the name of 127.0.0.1, which took 35 seconds on some Macs.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


class Server(Local):
    def __init__(self, app, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.app, self.token = app, secrets.token_urlsafe(32)
        self.host = f"127.0.0.1:{self.server_address[1]}"
        self.origin = f"http://{self.host}"
        self.url = f"{self.origin}/#{self.token}"
        self.refused = []

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, kind="application/json"):
        data = body.encode() if isinstance(body, str) else live.encode(body).encode()
        self.send_response(status)
        for name, value in (
                ("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(data))),
                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                 "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def done(self, session, **more):
        """Answer with the page after a change. That it was made stands, also if this fails."""
        try:
            page = self.server.app.shown(session)
        except live.ERRORS as error:
            return self.reply(202, dict(more, problem=f"done, but not shown: {error}"))
        self.reply(200, dict(page, **more))

    def refusal(self):
        """Why this request is not the owner's own page, or None."""
        # An exact Host stops a foreign name that was rebound to 127.0.0.1.
        if self.headers.get_all("Host") != [self.server.host]:
            return "host"
        origin = self.headers.get("Origin")
        if self.path.startswith("/api/editor/"):
            # A tool, not a page: it sends no Origin, and a foreign page's is refused.
            self.editor = self.server.app.editors.who(self.headers.get("X-Rattle-Token", ""))
            if origin not in (None, self.server.origin):
                return "origin"
            return None if self.editor else "token"
        if origin != self.server.origin and (origin is not None or self.command != "GET"):
            return "origin"
        if self.path.startswith("/api/"):
            given = self.headers.get("X-Rattle-Token", "")
            if not hmac.compare_digest(given.encode(), self.server.token.encode()):
                return "token"
        return None

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def handle_request(self):
        reason = self.refusal()
        if reason:
            self.server.refused.append(reason)
            return self.reply(403, {"refused": reason})
        try:
            body = {}
            if self.command == "POST":
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= LIMIT:
                    return self.reply(413, {"error": "request too large"})
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("expected an object")
            self.route(body)
        except live.ERRORS + (KeyError, TypeError) as error:
            self.reply(409, {"error": str(error)})

    def route(self, body):
        app = self.server.app
        session = self.headers.get("X-Rattle-Session", "")
        if (self.command, self.path) == ("POST", "/api/session"):
            session = secrets.token_urlsafe(16)
            app.viewers[session] = [set(), time.monotonic()]
            return self.reply(200, {"session": session})
        if (self.command, self.path) in (("POST", "/api/disclose"), ("POST", "/api/leave")):
            fields = app.viewer(session)
            if fields is None:
                raise ValueError("this viewing session is over, reload the page")
            if self.path == "/api/leave":
                app.viewers.pop(session, None)
            else:
                fields.add(str(body["field"]))
            return self.reply(200, app.shown(session))
        if (self.command, self.path) == ("GET", "/"):
            return self.reply(200, (HERE / "page.html").read_text(), "text/html")
        if (self.command, self.path) == ("GET", "/api/state"):
            return self.reply(200, app.shown(session))
        if (self.command, self.path) == ("POST", "/api/action"):
            app.action(body["action"])
            return self.done(session)
        if (self.command, self.path) == ("POST", "/api/pause"):
            with app.lock:  # The answer says that no tick is under way.
                app.paused = bool(body["paused"])
            return self.done(session)
        if (self.command, self.path) == ("POST", "/api/source"):
            return self.reply(200, app.source_at(body["version"], body["file"], body["line"]))
        editors = app.editors
        if (self.command, self.path) == ("GET", "/api/editor/status"):
            return self.reply(200, {"editor": self.editor, "version": app.current_version(),
                                    "proposals": [p for p in editors.proposals()
                                                  if p["editor"] == self.editor],
                                    "notices": editors.notices(self.editor)})
        if (self.command, self.path) == ("POST", "/api/editor/build"):
            return self.reply(200, editors.build(self.editor))
        if (self.command, self.path) == ("POST", "/api/trial"):
            app.trial.approve(body["revision"])
            return self.done(session)
        if (self.command, self.path) == ("POST", "/api/editors"):
            return self.reply(200, editors.add(body["name"]))
        if self.command == "POST" and self.path in ("/api/swap", "/api/reject", "/api/keep", "/api/undo"):
            if self.path == "/api/swap":
                editors.swap(body["ticket"])
            elif self.path == "/api/reject":
                editors.reject(body["ticket"])
            elif self.path == "/api/undo":
                editors.undo()
            else:
                return self.done(session, kept=editors.keep(body["editor"]))
            return self.done(session)
        self.reply(404, {"error": "no such page"})


def start(source, database, native, port=0, tick=None, confine=False):
    """Serve in background threads. Return the server, whose app watches the source."""
    app = App(source, database, native, tick=tick, confine=confine)
    server = Server(app, port)
    threading.Thread(target=app.watch, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if tick is not None:
        threading.Thread(target=app.ticker, daemon=True).start()
    return server


def stop(server):
    server.app.stop.set()
    server.shutdown()
    server.server_close()


def main(prefix=None):
    if prefix is None:
        parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
        parser.add_argument("source", type=Path, help="main.rt or a .crates manifest")
        parser.add_argument("--native", required=True, help="Rattle installation or bootstrap prefix")
    else:
        parser = argparse.ArgumentParser(prog="rattle-live web", description=(
            "Open the printed address in a browser. Keep it private. "
            "Only use trusted programs. Saving a file can run it without proof checking."))
        parser.set_defaults(native=prefix)
        parser.add_argument("source", type=Path, nargs="?", default=Path("app.crates"),
                            help="main.rt or a .crates manifest (default app.crates)")
    parser.add_argument("--db", type=Path, help="default .rattle-live.sqlite beside the source")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--tick", type=live.seconds, help='send the "tick" action every TICK seconds')
    parser.add_argument("--confine", action="store_true", help="run the program in a sandbox")
    args = parser.parse_args(None if prefix is None else sys.argv[2:])
    if not args.source.is_file():
        parser.error(f"missing source {args.source}")
    database = args.db or args.source.parent / ".rattle-live.sqlite"
    server = start(args.source, database, args.native, args.port, args.tick, args.confine)
    print(server.url, flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        stop(server)
        return 0


if __name__ == "__main__":
    sys.exit(main())
