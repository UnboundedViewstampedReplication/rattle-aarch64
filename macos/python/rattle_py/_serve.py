# SPDX-License-Identifier: Apache-2.0
"""The page's server for live.py: _serve.py PROJECT DATABASE PREFIX DRIVER, until its input ends."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
TOOLS = HERE / "_macos" if (HERE / "_macos").is_dir() else HERE.parents[1]
sys.path.insert(0, str(TOOLS / "page"))
import serve  # noqa: E402

project, database, prefix, driver = sys.argv[1:]
serve.live.HERE = Path(driver).parents[1]  # Where live.py finds the build driver.
server = serve.start(project, database, prefix)
print(server.url, flush=True)
sys.stdin.read()
serve.stop(server)
