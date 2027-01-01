#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The process that measure.py clicks at: the served page or the keyed store on one database.

  host.py page|keyed DATABASE PORT TOKEN [PROGRAM]

PROGRAM is activated before the first request is taken, as after a stop and a
start. Then it answers "swap PROGRAM", "undo" and "stop", one JSON list a line.
The page is macos/page/serve.py without its watcher, so nothing is compiled
here. The keyed store has no server of its own and gets a small one.
"""
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import sys
import threading

sys.dont_write_bytecode = True
MACOS = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(MACOS / "page"), str(MACOS / "keyed")]
import keyed  # noqa: E402
import serve  # noqa: E402

LIMIT = 60  # seconds that one run of the program may take


class Page:
    def __init__(self, database, token):
        self.app = serve.App(database.parent / "orders.rt", database, "", timeout=LIMIT)
        self.token = token

    def swap(self, program):
        """What the page does with a finished build."""
        self.app.commit(self.app.arguments("load"), Path(program), None)

    def undo(self):
        self.app.editors.undo()

    def server(self, port):
        server = serve.Server(self.app, port)
        server.token = self.token  # A new start has a new one, which the clients could not know.
        return server


class Keyed:
    def __init__(self, database, token):
        self.store = keyed.Keyed(database, timeout=LIMIT)
        self.swap, self.undo = self.store.switch, self.store.rollback

    def server(self, port):
        store = self.store

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                try:
                    status, reply = 200, {"version": store.send(body["key"], body["action"])[0]}
                except keyed.live.ERRORS as error:
                    status, reply = 409, {"error": str(error)}
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        return serve.Local(("127.0.0.1", port), Handler)


def say(value):
    print(json.dumps(value), flush=True)


def main():
    kind, database, port, token, *program = sys.argv[1:]
    host = {"page": Page, "keyed": Keyed}[kind](Path(database), token)
    if program:
        host.swap(program[0])
    server = host.server(int(port))
    # Closing waits for the requests that are running, so each one taken is answered.
    server.daemon_threads = False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    say(server.server_address[1])
    for line in sys.stdin:
        name, *arguments = json.loads(line)
        if name == "stop":
            break
        getattr(host, name)(*arguments)
        say(name)
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main()
