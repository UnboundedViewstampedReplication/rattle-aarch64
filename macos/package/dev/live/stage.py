#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Add the live and trace tools to an unpacked, trusted Mac preview."""
import argparse
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = ("rattle-live", "rattle-trace")
FILES = (
    "macos/live.py", "macos/compare.py", "macos/trials/trial.py", "macos/trials/restrict.sb", "macos/live/main.rt", "macos/live/step.rt",
    "macos/live/step.c", "macos/live/step.py", "macos/llvm/lower.py",
    *("macos/page/" + name for name in (
        "serve.py", "page.html", "editors.py", "compose.py", "notices.py", "prove.py",
        "demo/app.crates", "demo/main.rt", "demo/widgets/lib.rt", "demo/page/lib.rt")),
    "macos/trace/rat_trace.py", "macos/trace/sources.py", "macos/trace/score.c",
    "macos/trace/observe.h", "macos/validate.py", "macos/macho.py", "macos/cross.py",
    "macos/bootstrap/explain.py",
    "macos/dialect/differential.py",
    "macos/library/build.py", "macos/library/staticlib.py",
    "macos/manifest/manifest_build.py", "macos/manifest/crates.py", "macos/manifest/foreign.py",
    "macos/hosted/native.py", "macos/hosted/hosted.c", "macos/hosted/layout.py", "macos/hosted/mixed.py",
    "macos/inspect/show.py", "macos/optimizer/mir_replay.py", "macos/optimizer/capture.py",
    "macos/rebuild/inputs.py", "macos/llvm/run.py", "macos/bootstrap/handoff.py",
    "rattle/compiler/cli/src/macos.rt",
    "macos/bootstrap/build.py", "macos/bootstrap/cache.py", "macos/bootstrap/project.py",
    *("rattle/compiler/backend/aarch64/macos/" + name for name in (
        "gate.s", "link.sh", "shim.c", "linux-error.h", "placed.h", "fs.h", "epoll.h", "io.h", "signals.h",
        "net.h", "process.h", "library.s", "library.h")),
)


def stage(tree, prefix):
    tree = tree.resolve(strict=True)
    prefix = prefix.resolve(strict=True)
    if not (prefix / "bin/rattle-bootstrap").is_file():
        raise ValueError("install the baseline preview into PREFIX first")
    items = [(tree / f, prefix / "share/rattle" / f,
              0o755 if f.endswith("/link.sh") else 0o644) for f in FILES]
    items += [(HERE / name, prefix / "bin" / name, 0o755) for name in TOOLS]
    items += [(HERE / name, prefix / "share/rattle/macos/live" / name, 0o644)
              for name in ("app.py", "app.m")]
    pending = []
    for src, dst, mode in items:
        if not src.is_file() or src.is_symlink() or src.resolve() != src:
            raise ValueError(f"expected regular source file {src}")
        if dst.is_symlink() or dst.resolve() != dst:
            raise ValueError(f"unexpected symlink in {dst}")
        data = src.read_bytes()
        if dst.exists():
            if not dst.is_file() or dst.read_bytes() != data or (
                    dst.name in TOOLS and not dst.stat().st_mode & 0o100):
                raise ValueError(f"conflicting file {dst}")
        else:
            pending.append((dst, data, mode))
    for dst, data, mode in pending:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with dst.open("xb") as file:
            file.write(data)
        dst.chmod(mode)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("prefix", type=Path)
    args = parser.parse_args()
    try:
        stage(args.tree, args.prefix)
    except (OSError, ValueError) as error:
        parser.exit(1, f"stage: {error}\n")
