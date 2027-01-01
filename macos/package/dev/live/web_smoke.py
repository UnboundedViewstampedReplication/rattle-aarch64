#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the installed browser starter from a fresh directory, using Chrome or Safari."""
import argparse
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "page"))
from browser import Browser  # noqa: E402


def test(prefix, work, browser_class=Browser):
    cmd = prefix / "bin/rattle-live"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    result = subprocess.run([cmd, "new", "--web", "web project"], cwd=work, env=env,
                            check=True, capture_output=True, timeout=30)
    project = work / "web project"
    if project / "app.crates" != work / json.loads(result.stdout)["path"]:
        raise ValueError("the web starter did not name its manifest")
    source = project / "main.rt"
    browser = browser_class()
    try:
        with subprocess.Popen([cmd, "web", "--confine"], cwd=project, env=env,
                              stdout=subprocess.PIPE, text=True) as server:
            try:
                if not select.select([server.stdout], [], [], 30)[0]:
                    raise TimeoutError("no address from rattle-live web")
                address = server.stdout.readline().strip()
                if not address.startswith("http://127.0.0.1:"):
                    raise ValueError("no loopback address")
                browser.open(address)

                def shown(text):
                    browser.wait(f"document.body.innerText.includes({json.dumps(text)})")

                shown("count 0")
                browser.click("#source-1")
                shown("button  widgets/lib.rt:")
                browser.click("#do-add")
                shown("count 10")
                source.write_text(source.read_text().replace("STEP: u64 = 10", "STEP: u64 = 7"))
                shown("Add 7")
                browser.reload()
                shown("count 10")
                browser.click("#do-add")
                shown("count 17")
                browser.click("#undo")
                shown("Add 10")
                browser.click("#do-add")
                shown("count 27")
            finally:
                if server.poll() is None:
                    server.send_signal(signal.SIGINT)
                    try:
                        server.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        raise
            if server.returncode:
                raise RuntimeError(f"server exited with {server.returncode}")
    finally:
        browser.close()
    print("PASS web starter, source trace, state, edit, reload and undo")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("prefix", type=Path)
    cli.add_argument("--safari", action="store_true", help="use a Safari automation window")
    args = cli.parse_args()
    browser = Browser
    if args.safari:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from safari import Safari
        browser = Safari
    with tempfile.TemporaryDirectory() as tmp:
        test(args.prefix.resolve(strict=True), Path(tmp).resolve(), browser)
