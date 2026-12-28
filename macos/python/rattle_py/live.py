# SPDX-License-Identifier: Apache-2.0
"""Run a project live, send it actions, and get as data where what it shows was made.

    from rattle_py import live

    with live.start("game/app.crates", prefix="/path/to/rattle") as app:
        app.send("add")
        app.trace("add")[0]["at"]   # {"file": .., "line": .., "column": .., "text": ..}

The program and its page are those of macos/page, which this package carries. The
page's server runs in a process of its own, which ends with this one. It rebuilds
the project when a file is saved. Trusted projects only.
"""
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .runtime import RattleError

HERE = Path(__file__).resolve().parent
NONE_YET = "no version yet"


class LiveError(RattleError):
    """The project did not build, or the program refused an action."""


def _driver(prefix, driver):
    """The build driver: the one given, the installation's own, or this checkout's."""
    given = driver or os.getenv("RATTLE_PY_DRIVER")
    candidates = [Path(given)] if given else [Path(prefix) / "libexec/macos/bootstrap/build.py",
                                              HERE.parents[1] / "bootstrap/build.py"]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise ValueError("supply driver or set RATTLE_PY_DRIVER to a macos/bootstrap/build.py")


class Live:
    """A running project. `url` is its page, with this run's owner token."""

    def __init__(self, project, prefix, driver, database, timeout):
        prefix = prefix or os.getenv("RATTLE_PY_NATIVE")
        if not prefix:
            raise ValueError("supply prefix or set RATTLE_PY_NATIVE to a native bootstrap installation")
        project = Path(project).resolve(strict=True)
        self._work = tempfile.TemporaryDirectory(prefix="rattle-live-")
        database = Path(database) if database else Path(self._work.name) / "state.sqlite"
        # The server stops at the end of its input, so also when this process dies.
        self._server = subprocess.Popen(
            [sys.executable, "-I", "-B", str(HERE / "_serve.py"), str(project), str(database.resolve()),
             str(Path(prefix).resolve()), str(_driver(prefix, driver))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.url = self._server.stdout.readline().strip()
            if not self.url:
                raise LiveError("the page's server did not start")
            self._origin, self._token = self.url.split("/#")
            deadline = time.monotonic() + timeout
            while True:
                try:
                    self._ask("GET", "/api/state")
                    return
                except LiveError as error:
                    if str(error) != NONE_YET:
                        raise
                if time.monotonic() > deadline:
                    raise LiveError(f"the project did not build in {timeout} seconds")
                time.sleep(0.1)
        except BaseException:
            self.close()
            raise

    def _ask(self, method, path, body=None):
        host = self._origin.split("//")[1]
        connection = http.client.HTTPConnection(host, timeout=60)
        try:
            headers = {"Host": host, "X-Rattle-Token": self._token}
            if method == "POST":
                headers["Origin"] = self._origin
            connection.request(method, path, json.dumps(body or {}) if method == "POST" else None, headers)
            response = connection.getresponse()
            answer = json.loads(response.read())
        finally:
            connection.close()
        if response.status != 200:
            raise LiveError(answer.get("error") or f"refused: {answer}")
        return answer

    def status(self):
        """The version, the digest of its source, what it shows, and why the last save did not build."""
        answer = self._ask("GET", "/api/state")
        return {"version": answer["version"], "source": answer["source"],
                "elements": answer["view"]["elements"], "problem": answer["problem"]}

    def send(self, action):
        """Run one action of the program and return the status after it."""
        self._ask("POST", "/api/action", {"action": action})
        return self.status()

    def _source(self, version, mark):
        line = self._ask("POST", "/api/source", {"version": version, "file": mark["file"], "line": mark["line"]})
        return dict(mark, text=line["text"], edited=line["edited"])

    def trace(self, action=None):
        """Where each element that offers the action was made, or every element's place.

        `at` is None for an element made without a mark. `chain` is the calls that led
        to it, outermost first. The lines are those that the running version was built
        from, and `edited` says that the file has changed since."""
        status = self.status()
        rows = []
        for element in status["elements"]:
            if action is not None and element.get("action") != action:
                continue
            at = element.get("at")
            rows.append({"version": status["version"], "source": status["source"], "kind": element["kind"],
                         "shows": element["text"], "action": element.get("action") or None,
                         "at": self._source(status["version"], at) if at else None,
                         "chain": [self._source(status["version"], c) for c in element.get("chain") or []]})
        if not rows:
            raise LiveError(f"nothing on the page offers {action!r}" if action else "the page is empty")
        return rows

    def wait(self):
        """Wait until the server ends."""
        self._server.wait()

    def close(self):
        """Stop the server. Closing twice does nothing."""
        if self._server.stdin.closed:
            return
        self._server.stdin.close()
        try:
            self._server.wait(10)
        except subprocess.TimeoutExpired:
            self._server.kill()
            self._server.wait()
        self._server.stdout.close()
        self._work.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def start(project, *, prefix=None, driver=None, database=None, timeout=600):
    """Build PROJECT (a .rt file or a .crates list) and run it live. With DATABASE its state is kept."""
    return Live(project, prefix, driver, database, timeout)
