# SPDX-License-Identifier: Apache-2.0
"""Run the browser starter in a private Safari WebDriver session."""
import json
import socket
import subprocess
import time
import urllib.error
import urllib.request


class Safari:
    def __init__(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.driver = subprocess.Popen(["/usr/bin/safaridriver", "--port", str(port)])
        self.session = None
        self.client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            for attempt in range(25):
                try:
                    options = {"capabilities": {"alwaysMatch": {"browserName": "safari"}}}
                    self.session = self.request("/session", options)["sessionId"]
                    self.url += "/session/" + self.session
                    break
                except urllib.error.URLError:
                    if self.driver.poll() is not None or attempt == 24:
                        raise
                    time.sleep(0.2)
        except BaseException:
            self.close()
            raise

    def request(self, command, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.url + command, data=data,
                                     method="DELETE" if data is None else "POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with self.client.open(req, timeout=22) as response:
                return json.load(response)["value"]
        except urllib.error.HTTPError as error:
            raise RuntimeError(json.load(error)["value"]["message"]) from error

    def open(self, url):
        self.request("/url", {"url": url})

    def reload(self):
        self.request("/refresh", {})

    def click(self, selector):
        # Safari can complete a native click without dispatching it to a
        # background window. Test the DOM action without depending on focus.
        script = """
            const button = document.querySelector(arguments[0])
            if (!button || button.disabled || !button.getClientRects().length)
                throw new Error("Missing or unavailable button " + arguments[0])
            button.scrollIntoView({block: "center"})
            button.click()
        """
        self.request("/execute/sync", {"script": script, "args": [selector]})

    def wait(self, expression):
        until = time.monotonic() + 60
        while time.monotonic() < until:
            if self.request("/execute/sync", {"script": "return " + expression, "args": []}):
                return
            time.sleep(0.25)
        raise TimeoutError(expression)

    def close(self):
        try:
            if self.session:
                self.request("")
        finally:
            self.driver.terminate()
            self.driver.wait(timeout=15)
