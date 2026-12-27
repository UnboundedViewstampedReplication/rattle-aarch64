# SPDX-License-Identifier: Apache-2.0
"""Drive a headless Chrome with a fresh profile over its debugging pipe. Tests only."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import time

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class Browser:
    def __init__(self):
        self.profile = tempfile.mkdtemp(prefix="rattle-chrome-")
        down_read, self.down = os.pipe()
        self.up, up_write = os.pipe()

        def wire():
            # Chrome reads commands on fd 3 and writes replies on fd 4.
            a, b = os.dup(down_read), os.dup(up_write)
            os.dup2(a, 3)
            os.dup2(b, 4)

        self.process = subprocess.Popen(
            [CHROME, "--headless=new", "--remote-debugging-pipe", "--no-first-run",
             "--no-default-browser-check", "--disable-background-networking",
             "--disable-component-update", "--disable-sync", "--use-mock-keychain",
             f"--user-data-dir={self.profile}", "about:blank"],
            preexec_fn=wire, close_fds=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(down_read)
        os.close(up_write)
        self.buffer, self.serial = b"", 0
        target = self.call("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]

    def call(self, method, session=None, **params):
        self.serial += 1
        message = {"id": self.serial, "method": method, "params": params}
        if session:
            message["sessionId"] = session
        os.write(self.down, json.dumps(message).encode() + b"\0")
        end = time.monotonic() + 120
        while True:
            while b"\0" not in self.buffer:
                if not select.select([self.up], [], [], max(0, end - time.monotonic()))[0]:
                    raise TimeoutError(method)
                chunk = os.read(self.up, 65536)
                if not chunk:
                    raise RuntimeError("the browser closed its pipe")
                self.buffer += chunk
            raw, self.buffer = self.buffer.split(b"\0", 1)
            reply = json.loads(raw)
            if reply.get("id") == self.serial:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']}")
                return reply["result"]

    def open(self, url):
        self.call("Page.navigate", self.session, url=url)
        self.wait("document.readyState === 'complete' && location.href !== 'about:blank'")

    def reload(self):
        self.value("window.__old = true")
        self.call("Page.reload", self.session)
        self.wait("!window.__old && document.readyState === 'complete'")

    def value(self, expression):
        result = self.call("Runtime.evaluate", self.session, expression=expression,
                           returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in result:
            raise RuntimeError(f"page error in {expression}")
        return result["result"].get("value")

    def wait(self, expression, seconds=90):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                if self.value(expression):
                    return
            except RuntimeError:
                pass  # The page is between two documents.
            time.sleep(0.1)
        raise TimeoutError(f"the page never satisfied {expression}")

    def click(self, selector):
        """A real mouse click at the middle of the element."""
        box = self.value(f"(()=>{{const e=document.querySelector({json.dumps(selector)});"
                         "e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();"
                         "return [r.x+r.width/2,r.y+r.height/2]})()")
        for kind in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", self.session, type=kind, x=box[0], y=box[1],
                      button="left", clickCount=1)

    def close(self):
        try:
            self.call("Browser.close")
            self.process.wait(30)
        except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait()
        os.close(self.down)
        os.close(self.up)
        shutil.rmtree(self.profile, ignore_errors=True)
