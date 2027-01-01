# SPDX-License-Identifier: Apache-2.0
"""Launch the installed score keeper in AppKit, or handle one button event."""
import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "trace")]
import live
import sources

ACTIONS = ("win", "lose", "reset", "source")


def selected(source, action):
    """Recognize the score keeper's argument and single-line dispatch convention."""
    main = sources.declarations(source).get("main")
    if not main:
        raise ValueError("expected one top-level main function")
    first, decl, brace, end = main
    if "#" in sources.masked(source[first:decl]):
        raise ValueError("expected an unconditional main function")
    body = source[brace + 1:end - 1]
    code = sources.masked(body)
    groups = dict(sources.groups(code))
    arg = re.search(r"(?m)^[ \t]*let +action *= *std::env::args\(\)\.nth\(1\)\.unwrap\(\);", code)
    dispatch = re.search(r"(?m)^[ \t]*let +next *= *match +action\.as_str\(\) *\{", code)
    if not (arg and dispatch and arg.end() <= dispatch.start()
            and arg.end() - 1 in groups and dispatch.end() - 1 in groups
            and len(re.findall(r"\baction\b", code)) == 2):
        raise ValueError("expected the score keeper's top-level action input and dispatch")
    pos = dispatch.end()
    stop = groups[pos - 1] - 1
    rows = {}
    fallback = False
    for raw in body[pos:stop].splitlines(keepends=True):
        clean = code[pos:pos + len(raw)]
        here = brace + 1 + pos
        pos += len(raw)
        if not clean.strip():
            continue
        if fallback:
            raise ValueError("unexpected branch after the fallback")
        if raw.strip() == clean.strip() == "_ => return 2,":
            fallback = True
            continue
        arm = re.fullmatch(r'[ \t]*"(win|lose|reset|migrate)"[ \t]*(=>)[ \t]*'
                           r'[a-zA-Z0-9_().+*/% \t-]+,[ \t]*\n?', raw)
        if not arm or clean[arm.start(2):arm.end(2)] != "=>" or arm[1] in rows:
            raise ValueError("expected one simple branch per line for each score keeper action")
        start = here + len(raw) - len(raw.lstrip())
        # NSTextView offsets count UTF-16 code units, including those in comments.
        rows[arm[1]] = (source.count("\n", 0, start) + 1, raw.strip(),
                        len(source[:start].encode("utf-16-le")) // 2)
    if not fallback or set(rows) != {"win", "lose", "reset", "migrate"}:
        raise ValueError("missing score keeper action or fallback")
    return rows["win" if action == "source" else action]


def event(path, action):
    if action not in ACTIONS or path.suffix != ".rt":
        raise ValueError("expected a score keeper action and .rt source")
    args = argparse.Namespace(db=Path(".rattle-live.sqlite"), mode="status", editor=None,
                              session="main", timeout=5, show_state=True, words=[], action=action)
    before = live.operate(args)
    raw = path.read_bytes()
    source = raw.decode("utf-8").replace("\r\n", "\n")
    digest = live.fingerprint(path)
    if digest != before["source"] or raw != path.read_bytes():
        raise ValueError("source differs from the active build. Wait for a successful reload")
    line, selection, offset = selected(source, action)
    if action != "source":
        args.mode = "send"
        result = live.operate(args)
        if result["version"] != before["version"]:
            raise ValueError("version changed during the action. Check the score before retrying")
    args.mode = "status"
    after = live.operate(args)
    if before["version"] != after["version"] or digest != live.fingerprint(path):
        raise ValueError("source changed during the action. Check the score before retrying")
    return {"action": action, "source": str(path), "text": source, "line": line,
            "selection": selection, "offset": offset, "function": "main", "version": after["version"],
            "state": after["state"], "digest": digest, "source_sha256": hashlib.sha256(raw).hexdigest()}


@contextmanager
def watching(prefix, path):
    command = [prefix / "bin/rattle-live", "watch", "--installed", path]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, start_new_session=True) as proc:
        def events():
            for line in proc.stdout:
                print(line, file=sys.stderr, end="", flush=True)
                yield json.loads(line)

        def drain():
            for _ in events():
                pass

        reader = None
        try:
            for item in events():
                if item["event"] == "activated":
                    break
                if item["event"] != "building":
                    raise ValueError("initial build failed. Correct the source and retry")
            else:
                raise ValueError("watcher exited before the first activation")
            reader = threading.Thread(target=drain, daemon=True)
            reader.start()
            yield
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            if reader is not None:
                reader.join(timeout=5)


def launch(prefix=None):
    cli = argparse.ArgumentParser(prog=Path(sys.argv[0]).name + ("" if prefix else " app"),
        description="Open the score keeper in AppKit. Click a button to run the trusted "
                    "Rattle program and select its branch. Source displays the Win branch.")
    if prefix is None:
        cli.add_argument("source", type=Path)
    cli.add_argument("--check-click", choices=ACTIONS,
                     help="perform one actual AppKit click and exit. Score actions change state")
    args = cli.parse_args(sys.argv[1:] if prefix else sys.argv[2:])
    try:
        path = (Path("main.rt") if prefix else args.source).resolve(strict=True)
        with (watching(prefix, path) if prefix else nullcontext()), tempfile.TemporaryDirectory() as tmp:
            event(path, "source")
            tool = Path(tmp) / "Rattle Live"
            subprocess.run(["/usr/bin/xcrun", "clang", "-arch", "arm64", "-fobjc-arc",
                            "-mmacosx-version-min=26.0", "-framework", "Cocoa",
                            HERE / "app.m", "-o", tool], check=True, timeout=120)
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", tool],
                           check=True, timeout=20)
            return subprocess.run([tool, sys.executable, HERE / "app.py", path,
                                   args.check_click or ""],
                                  timeout=30 if args.check_click else None).returncode
    except KeyboardInterrupt:
        return 130
    except (*live.ERRORS, subprocess.SubprocessError) as error:
        cli.exit(1, f"app: {error}\n")


if __name__ == "__main__":
    try:
        print(json.dumps(event(Path(sys.argv[1]), sys.argv[2])))
    except live.ERRORS as error:
        sys.exit(str(error))
